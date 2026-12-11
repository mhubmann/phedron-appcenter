#!/usr/bin/env python3
"""
Phedron CycloneDX 1.6 Unified SBOM + AI-BOM Generator & Merger.

Stdlib-only script used by GitHub Actions to:
1. Enrich a container's Syft CycloneDX SBOM with source-manifest packages and
   an explicit AI-BOM inventory (AI/ML SDKs, model weights, external AI APIs,
   and synthetic/stochastic data profiles).
2. Merge per-service BOMs (backend, db-grpc, frontend) into a single release
   `bom.json` document conforming to CycloneDX 1.6 JSON.
"""

from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any
import uuid

CYCLONEDX_SCHEMA = "http://cyclonedx.org/schema/bom-1.6.schema.json"
CYCLONEDX_SPEC_VERSION = "1.6"

KNOWN_AI_PYTHON_PACKAGES: dict[str, str] = {
    "google-genai": "Google Gemini SDK",
    "google-generativeai": "Legacy Google Generative AI SDK",
    "openai": "OpenAI API SDK",
    "anthropic": "Anthropic Claude SDK",
    "langchain": "LangChain Orchestration Framework",
    "langchain-core": "LangChain Core",
    "llama-index": "LlamaIndex Framework",
    "transformers": "HuggingFace Transformers",
    "torch": "PyTorch Deep Learning Framework",
    "tensorflow": "TensorFlow ML Framework",
    "onnxruntime": "ONNX Runtime Inference Engine",
    "scikit-learn": "scikit-learn ML Library",
    "vllm": "vLLM Inference Server",
    "ollama": "Ollama Client",
    "mcp": "Model Context Protocol SDK",
}

KNOWN_AI_NPM_PACKAGES: dict[str, str] = {
    "@google/genai": "Google Gemini TypeScript SDK",
    "openai": "OpenAI Node/TS SDK",
    "@anthropic-ai/sdk": "Anthropic TypeScript SDK",
    "ai": "Vercel AI SDK",
    "langchain": "LangChain JS SDK",
    "@huggingface/inference": "HuggingFace Inference JS SDK",
    "onnxruntime-web": "ONNX Runtime Web",
    "@tensorflow/tfjs": "TensorFlow.js",
    "@modelcontextprotocol/sdk": "MCP TypeScript SDK",
}

SYNTHETIC_DATA_PACKAGES: dict[str, str] = {
    "faker": "Faker Stochastic Regional Customer & Address Generator",
}

MODEL_WEIGHT_EXTENSIONS = {
    ".onnx",
    ".safetensors",
    ".gguf",
    ".pt",
    ".pth",
    ".ckpt",
    ".tflite",
    ".h5",
    ".pb",
}

REQ_LINE_RE = re.compile(r"^\s*([A-Za-z0-9_.\-\[\]]+)\s*([<>=!~].+)?$")
MODEL_ID_RE = re.compile(
    r"""['"]((?:gemini|gpt|claude|llama|mistral|qwen|deepseek|text-embedding)[a-zA-Z0-9._\-:]{2,})['"]"""
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_pkg_name(raw: str) -> str:
    base = raw.split("[", 1)[0].strip()
    return re.sub(r"[-_.]+", "-", base).lower()


def _parse_requirements(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    items: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.split("#", 1)[0].strip()
        if not stripped or stripped.startswith("-"):
            continue
        m = REQ_LINE_RE.match(stripped)
        if not m:
            continue
        raw_name = m.group(1).split("[", 1)[0]
        spec = (m.group(2) or "").strip()
        items.append(
            {
                "name": raw_name,
                "norm": _normalize_pkg_name(raw_name),
                "version": spec or "unspecified",
                "ecosystem": "pypi",
            }
        )
    return items


def _parse_package_json(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    items: list[dict[str, str]] = []
    for section, scope in (("dependencies", "required"), ("devDependencies", "optional")):
        deps = data.get(section) or {}
        for name, version in deps.items():
            items.append(
                {
                    "name": name,
                    "norm": name.lower(),
                    "version": str(version),
                    "ecosystem": "npm",
                    "scope": scope,
                }
            )
    return items


def _scan_ai_inventory(scan_dirs: list[Path], repo_root: Path) -> dict[str, Any]:
    ai_sdks: dict[str, dict[str, str]] = {}
    synthetic_generators: dict[str, dict[str, str]] = {}
    model_files: list[dict[str, Any]] = []
    detected_model_ids: set[str] = set()
    profile_datasets: list[dict[str, Any]] = []

    for scan_dir in scan_dirs:
        if not scan_dir.exists():
            continue

        for req_path in scan_dir.rglob("requirements.txt"):
            for pkg in _parse_requirements(req_path):
                norm = pkg["norm"]
                if norm in KNOWN_AI_PYTHON_PACKAGES:
                    ai_sdks[f"pypi:{norm}"] = {
                        "name": pkg["name"],
                        "version": pkg["version"],
                        "ecosystem": "pypi",
                        "role": KNOWN_AI_PYTHON_PACKAGES[norm],
                        "source": str(req_path.relative_to(repo_root)),
                    }
                elif norm in SYNTHETIC_DATA_PACKAGES:
                    synthetic_generators[f"pypi:{norm}"] = {
                        "name": pkg["name"],
                        "version": pkg["version"],
                        "ecosystem": "pypi",
                        "role": SYNTHETIC_DATA_PACKAGES[norm],
                        "source": str(req_path.relative_to(repo_root)),
                    }

        for pkg_json in scan_dir.rglob("package.json"):
            if "node_modules" in pkg_json.parts:
                continue
            for pkg in _parse_package_json(pkg_json):
                norm = pkg["norm"]
                if norm in KNOWN_AI_NPM_PACKAGES:
                    ai_sdks[f"npm:{norm}"] = {
                        "name": pkg["name"],
                        "version": pkg["version"],
                        "ecosystem": "npm",
                        "role": KNOWN_AI_NPM_PACKAGES[norm],
                        "source": str(pkg_json.relative_to(repo_root)),
                    }

        for path in scan_dir.rglob("*"):
            if not path.is_file():
                continue
            if any(
                part in {"node_modules", "dist", ".git", ".github", ".aistudio", "__pycache__", "generated"}
                for part in path.parts
            ):
                continue

            suffix = path.suffix.lower()
            rel = str(path.relative_to(repo_root))

            if suffix in MODEL_WEIGHT_EXTENSIONS:
                model_files.append(
                    {
                        "name": path.name,
                        "path": rel,
                        "size_bytes": path.stat().st_size,
                        "sha256": _sha256_file(path),
                    }
                )

            if path.name in {"region-profiles.json", "business-profiles.json"} or (
                suffix == ".json" and "config" in path.parts
            ):
                profile_datasets.append(
                    {
                        "name": path.name,
                        "path": rel,
                        "sha256": _sha256_file(path),
                    }
                )

            if suffix == ".py":
                text = path.read_text(encoding="utf-8", errors="ignore")
                try:
                    tree = ast.parse(text)
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Import):
                            for alias in node.names:
                                top = _normalize_pkg_name(alias.name.split(".")[0])
                                if top == "google" and "genai" in alias.name:
                                    top = "google-genai"
                                if top in KNOWN_AI_PYTHON_PACKAGES and f"pypi:{top}" not in ai_sdks:
                                    ai_sdks[f"pypi:{top}"] = {
                                        "name": top,
                                        "version": "imported",
                                        "ecosystem": "pypi",
                                        "role": KNOWN_AI_PYTHON_PACKAGES[top],
                                        "source": rel,
                                    }
                        elif isinstance(node, ast.ImportFrom) and node.module:
                            top = _normalize_pkg_name(node.module.split(".")[0])
                            if node.module.startswith("google.genai"):
                                top = "google-genai"
                            if top in KNOWN_AI_PYTHON_PACKAGES and f"pypi:{top}" not in ai_sdks:
                                ai_sdks[f"pypi:{top}"] = {
                                    "name": top,
                                    "version": "imported",
                                    "ecosystem": "pypi",
                                    "role": KNOWN_AI_PYTHON_PACKAGES[top],
                                    "source": rel,
                                }
                except SyntaxError:
                    pass
                for match in MODEL_ID_RE.findall(text):
                    detected_model_ids.add(match)
            elif suffix in {".ts", ".tsx", ".js", ".jsx"}:
                text = path.read_text(encoding="utf-8", errors="ignore")
                for match in MODEL_ID_RE.findall(text):
                    detected_model_ids.add(match)

    return {
        "ai_sdks": list(ai_sdks.values()),
        "synthetic_generators": list(synthetic_generators.values()),
        "model_files": model_files,
        "detected_model_ids": sorted(detected_model_ids),
        "profile_datasets": profile_datasets,
    }


def _build_ai_bom_components(
    inventory: dict[str, Any], service_label: str
) -> list[dict[str, Any]]:
    components: list[dict[str, Any]] = []

    for sdk in inventory["ai_sdks"]:
        components.append(
            {
                "bom-ref": f"ai-sdk:{service_label}:{sdk['ecosystem']}:{sdk['name']}",
                "type": "library",
                "name": sdk["name"],
                "version": sdk["version"],
                "description": sdk["role"],
                "properties": [
                    {"name": "phedron:bom:kind", "value": "ai-bom"},
                    {"name": "phedron:ai:category", "value": "ai-sdk"},
                    {"name": "phedron:service", "value": service_label},
                    {"name": "phedron:source", "value": sdk["source"]},
                ],
            }
        )

    for model in inventory["model_files"]:
        components.append(
            {
                "bom-ref": f"ai-model:{service_label}:{model['sha256'][:12]}",
                "type": "machine-learning-model",
                "name": model["name"],
                "version": model["sha256"][:12],
                "hashes": [{"alg": "SHA-256", "content": model["sha256"]}],
                "modelCard": {
                    "modelParameters": {
                        "task": "Embedded ML model artifact",
                        "architectureFamily": Path(model["name"]).suffix.lstrip("."),
                    },
                    "considerations": {
                        "technicalLimitations": [
                            f"Artifact size {model['size_bytes']} bytes at {model['path']}"
                        ]
                    },
                },
                "properties": [
                    {"name": "phedron:bom:kind", "value": "ai-bom"},
                    {"name": "phedron:ai:category", "value": "model-weights"},
                    {"name": "phedron:service", "value": service_label},
                    {"name": "phedron:source", "value": model["path"]},
                ],
            }
        )

    for model_id in inventory["detected_model_ids"]:
        components.append(
            {
                "bom-ref": f"ai-remote-model:{service_label}:{model_id}",
                "type": "machine-learning-model",
                "name": model_id,
                "version": "remote-api",
                "modelCard": {
                    "modelParameters": {
                        "task": "Remote AI API model reference",
                    }
                },
                "properties": [
                    {"name": "phedron:bom:kind", "value": "ai-bom"},
                    {"name": "phedron:ai:category", "value": "external-model-reference"},
                    {"name": "phedron:service", "value": service_label},
                ],
            }
        )

    for gen in inventory["synthetic_generators"]:
        components.append(
            {
                "bom-ref": f"ai-synth:{service_label}:{gen['name']}",
                "type": "data",
                "name": f"synthetic-shopper-generator:{gen['name']}",
                "version": gen["version"],
                "description": (
                    f"{gen['role']}. Stochastic / Faker-based synthesis only; "
                    "no generative LLM inference."
                ),
                "properties": [
                    {"name": "phedron:bom:kind", "value": "ai-bom"},
                    {"name": "phedron:ai:category", "value": "synthetic-data-generator"},
                    {"name": "phedron:service", "value": service_label},
                    {"name": "phedron:source", "value": gen["source"]},
                ],
            }
        )

    for ds in inventory["profile_datasets"]:
        components.append(
            {
                "bom-ref": f"ai-dataset:{service_label}:{ds['name']}:{ds['sha256'][:12]}",
                "type": "data",
                "name": ds["name"],
                "version": ds["sha256"][:12],
                "hashes": [{"alg": "SHA-256", "content": ds["sha256"]}],
                "description": "JSON configuration dataset governing simulation parameters and geographic containment.",
                "properties": [
                    {"name": "phedron:bom:kind", "value": "ai-bom"},
                    {"name": "phedron:ai:category", "value": "profile-dataset"},
                    {"name": "phedron:service", "value": service_label},
                    {"name": "phedron:source", "value": ds["path"]},
                ],
            }
        )

    return components


def _ai_summary_properties(inventory: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "name": "phedron:ai-bom:embedded-weights-count",
            "value": str(len(inventory["model_files"])),
        },
        {
            "name": "phedron:ai-bom:external-models-count",
            "value": str(len(inventory["detected_model_ids"])),
        },
        {
            "name": "phedron:ai-bom:ai-sdks-count",
            "value": str(len(inventory["ai_sdks"])),
        },
        {
            "name": "phedron:ai-bom:synthetic-generators-count",
            "value": str(len(inventory["synthetic_generators"])),
        },
        {
            "name": "phedron:ai-bom:profile-datasets-count",
            "value": str(len(inventory["profile_datasets"])),
        },
        {
            "name": "phedron:ai-bom:llm-runtime-present",
            "value": "true"
            if (inventory["model_files"] or inventory["detected_model_ids"] or inventory["ai_sdks"])
            else "false",
        },
    ]


def _component_dedup_key(comp: dict[str, Any]) -> str:
    if comp.get("purl"):
        return f"purl:{comp['purl']}"
    if comp.get("bom-ref"):
        return f"ref:{comp['bom-ref']}"
    return f"id:{comp.get('type', 'unknown')}:{comp.get('name', '')}:{comp.get('version', '')}"


def _merge_properties(existing: list[dict[str, str]], incoming: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = {(p.get("name", ""), p.get("value", "")) for p in existing}
    merged = list(existing)
    for prop in incoming:
        key = (prop.get("name", ""), prop.get("value", ""))
        if key not in seen:
            seen.add(key)
            merged.append(prop)
    return merged


def _enrich_service_bom(args: argparse.Namespace) -> None:
    repo_root = Path(args.repo_root).resolve()
    service_dir = (repo_root / args.service).resolve()

    if args.input_sbom and Path(args.input_sbom).is_file():
        bom: dict[str, Any] = json.loads(Path(args.input_sbom).read_text(encoding="utf-8"))
    else:
        bom = {
            "bomFormat": "CycloneDX",
            "specVersion": CYCLONEDX_SPEC_VERSION,
            "version": 1,
            "metadata": {},
            "components": [],
        }

    bom["$schema"] = CYCLONEDX_SCHEMA
    bom["bomFormat"] = "CycloneDX"
    bom["specVersion"] = CYCLONEDX_SPEC_VERSION
    bom["serialNumber"] = f"urn:uuid:{uuid.uuid4()}"
    bom.setdefault("version", 1)

    now_iso = datetime.now(timezone.utc).isoformat()
    metadata = bom.setdefault("metadata", {})
    metadata["timestamp"] = now_iso

    tools = metadata.get("tools")
    enricher_tool = {
        "type": "application",
        "name": "phedron-sbom-aibom-generator",
        "version": "1.0.0",
    }
    if isinstance(tools, dict):
        tool_components = tools.setdefault("components", [])
        tool_components.append(enricher_tool)
    else:
        metadata["tools"] = {
            "components": [
                {"type": "application", "name": "anchore-syft"},
                enricher_tool,
            ]
        }

    metadata_props = metadata.get("properties") or []
    metadata_props = _merge_properties(
        metadata_props,
        [
            {"name": "phedron:service", "value": args.service},
            {"name": "phedron:image:ref", "value": args.image_ref},
            {"name": "phedron:image:digest", "value": args.image_digest},
            {"name": "phedron:vcs:sha", "value": args.commit_sha},
        ],
    )

    components: list[dict[str, Any]] = list(bom.get("components") or [])
    for comp in components:
        comp["properties"] = _merge_properties(
            list(comp.get("properties") or []),
            [
                {"name": "phedron:bom:kind", "value": "sbom"},
                {"name": "phedron:service", "value": args.service},
            ],
        )

    inventory = _scan_ai_inventory([service_dir], repo_root)
    ai_components = _build_ai_bom_components(inventory, args.service)
    metadata["properties"] = _merge_properties(metadata_props, _ai_summary_properties(inventory))

    existing_by_key: dict[str, dict[str, Any]] = {
        _component_dedup_key(c): c for c in components
    }
    for ai_comp in ai_components:
        k = _component_dedup_key(ai_comp)
        if k in existing_by_key:
            existing_by_key[k]["properties"] = _merge_properties(
                list(existing_by_key[k].get("properties") or []),
                list(ai_comp.get("properties") or []),
            )
        else:
            existing_by_key[k] = ai_comp
            components.append(ai_comp)

    bom["components"] = components

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bom, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _merge_release_bom(args: argparse.Namespace) -> None:
    repo_root = Path(args.repo_root).resolve()
    now_iso = datetime.now(timezone.utc).isoformat()

    merged_components: dict[str, dict[str, Any]] = {}
    merged_dependencies: dict[str, set[str]] = {}
    image_props: list[dict[str, str]] = []
    tools_seen: dict[str, dict[str, Any]] = {}

    for input_path_str in args.inputs:
        input_path = Path(input_path_str)
        if not input_path.is_file():
            continue
        doc = json.loads(input_path.read_text(encoding="utf-8"))
        doc_meta = doc.get("metadata") or {}

        for prop in doc_meta.get("properties") or []:
            if prop.get("name") in {"phedron:image:ref", "phedron:image:digest"}:
                image_props.append(prop)

        tools = doc_meta.get("tools")
        if isinstance(tools, dict):
            for t in tools.get("components") or []:
                tools_seen[t.get("name", "unknown")] = t

        for comp in doc.get("components") or []:
            key = _component_dedup_key(comp)
            if key in merged_components:
                merged_components[key]["properties"] = _merge_properties(
                    list(merged_components[key].get("properties") or []),
                    list(comp.get("properties") or []),
                )
            else:
                merged_components[key] = comp

        for dep in doc.get("dependencies") or []:
            ref = dep.get("ref")
            if not ref:
                continue
            targets = merged_dependencies.setdefault(ref, set())
            for target in dep.get("dependsOn") or []:
                targets.add(target)

    # Scan container service directories & DB seed config for repo-wide AI-BOM inventory
    service_dirs = [
        p
        for p in (
            repo_root / "backend",
            repo_root / "db-grpc",
            repo_root / "frontend",
            repo_root / "db",
        )
        if p.exists()
    ]
    repo_inventory = _scan_ai_inventory(service_dirs, repo_root)
    for ai_comp in _build_ai_bom_components(repo_inventory, "platform"):
        key = _component_dedup_key(ai_comp)
        if key in merged_components:
            merged_components[key]["properties"] = _merge_properties(
                list(merged_components[key].get("properties") or []),
                list(ai_comp.get("properties") or []),
            )
        else:
            merged_components[key] = ai_comp

    components_list = sorted(
        merged_components.values(),
        key=lambda c: (str(c.get("type", "")), str(c.get("name", "")), str(c.get("version", ""))),
    )

    dependencies_list = [
        {"ref": ref, "dependsOn": sorted(targets)}
        for ref, targets in sorted(merged_dependencies.items())
    ]

    sbom_count = sum(
        1
        for c in components_list
        if any(
            p.get("name") == "phedron:bom:kind" and p.get("value") == "sbom"
            for p in (c.get("properties") or [])
        )
    )
    aibom_count = sum(
        1
        for c in components_list
        if any(
            p.get("name") == "phedron:bom:kind" and p.get("value") == "ai-bom"
            for p in (c.get("properties") or [])
        )
    )

    root_metadata_props = _merge_properties(
        [
            {"name": "phedron:vcs:sha", "value": args.commit_sha},
            {"name": "phedron:release:version", "value": args.version},
            {"name": "phedron:bom:total-components", "value": str(len(components_list))},
            {"name": "phedron:bom:sbom-components", "value": str(sbom_count)},
            {"name": "phedron:bom:aibom-components", "value": str(aibom_count)},
        ],
        image_props + _ai_summary_properties(repo_inventory),
    )

    unified_bom: dict[str, Any] = {
        "$schema": CYCLONEDX_SCHEMA,
        "bomFormat": "CycloneDX",
        "specVersion": CYCLONEDX_SPEC_VERSION,
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": now_iso,
            "tools": {"components": list(tools_seen.values())},
            "component": {
                "bom-ref": f"phedron-order-manager@{args.version}",
                "type": "application",
                "name": "phedron-order-manager",
                "version": args.version,
                "description": (
                    "Phedron Order Manager & Shopper Simulation Platform "
                    "(FastAPI backend, PostgreSQL gRPC gateway, React PWA frontend)."
                ),
            },
            "properties": root_metadata_props,
        },
        "components": components_list,
        "dependencies": dependencies_list,
        "compositions": [
            {
                "bom-ref": f"composition:{args.version}",
                "aggregate": "complete",
            }
        ],
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(unified_bom, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate unified CycloneDX 1.6 SBOM + AI-BOM.")
    sub = parser.add_subparsers(dest="command", required=True)

    enrich = sub.add_parser("enrich-service", help="Enrich a container Syft SBOM with AI-BOM inventory.")
    enrich.add_argument("--service", required=True)
    enrich.add_argument("--input-sbom", required=False, default="")
    enrich.add_argument("--image-ref", required=True)
    enrich.add_argument("--image-digest", required=True)
    enrich.add_argument("--commit-sha", required=True)
    enrich.add_argument("--repo-root", default=".")
    enrich.add_argument("--output", required=True)

    merge = sub.add_parser("merge", help="Merge per-service SBOM+AI-BOM files into bom.json.")
    merge.add_argument("--inputs", nargs="+", required=True)
    merge.add_argument("--version", required=True)
    merge.add_argument("--commit-sha", required=True)
    merge.add_argument("--repo-root", default=".")
    merge.add_argument("--output", default="bom.json")

    parsed = parser.parse_args()
    if parsed.command == "enrich-service":
        _enrich_service_bom(parsed)
    elif parsed.command == "merge":
        _merge_release_bom(parsed)


if __name__ == "__main__":
    main()
