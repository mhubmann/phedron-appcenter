import React, { useState } from 'react';

export const PHEDRON_LOGO_SRC =
  '/assets/aistudio/edit-the-logo--remove-the-white--phedron--wordmark_25974390.png';

interface PhedronMarkProps {
  className?: string;
}

const PhedronFallbackSvg: React.FC<{ className?: string }> = ({ className = 'h-7 w-7' }) => (
  <svg
    viewBox="0 0 36 36"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    className={className}
    aria-hidden="true"
  >
    <rect width="36" height="36" rx="8" fill="#080F14" />
    <polygon
      points="17,4 27.5,10 27.5,26 17,32 6.5,26 6.5,10"
      fill="#0E1C2A"
      stroke="#22D3EE"
      strokeWidth="1.4"
      strokeLinejoin="round"
    />
    <rect x="6.5" y="14.5" width="21" height="7" fill="#080F14" stroke="#22D3EE" strokeWidth="0.9" />
    <line x1="9.5" y1="18" x2="24.5" y2="18" stroke="#FFFFFF" strokeWidth="1.4" strokeLinecap="round" />
    <circle cx="17" cy="4" r="1.6" fill="#67E8F9" />
    <circle cx="27.5" cy="10" r="1.5" fill="#22D3EE" />
    <circle cx="27.5" cy="26" r="1.5" fill="#67E8F9" />
    <circle cx="17" cy="32" r="1.5" fill="#22D3EE" />
    <circle cx="6.5" cy="26" r="1.5" fill="#67E8F9" />
    <circle cx="6.5" cy="10" r="1.5" fill="#22D3EE" />
    <circle cx="31" cy="14" r="1" fill="#22D3EE" fillOpacity="0.7" />
    <circle cx="32.5" cy="20" r="0.9" fill="#67E8F9" fillOpacity="0.55" />
  </svg>
);

/**
 * Compact square Phedron logo mark displaying the simplified cyan geodesic logo
 * with a clean SVG fallback if static image loading fails.
 */
export const PhedronMark: React.FC<PhedronMarkProps> = ({ className = 'h-7 w-7' }) => {
  const [failed, setFailed] = useState(false);

  if (failed) {
    return <PhedronFallbackSvg className={className} />;
  }

  return (
    <span
      className={`inline-flex items-center justify-center overflow-hidden rounded-lg bg-[#080f14] border border-cyan-400/25 shrink-0 ${className}`}
    >
      <img
        src={PHEDRON_LOGO_SRC}
        alt="Phedron logo"
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className="h-full w-full object-cover scale-[1.48]"
      />
    </span>
  );
};

interface PhedronHeroLogoProps {
  className?: string;
}

/**
 * Larger unboxed simplified logo display blended smoothly into dark #080f14/#060a0f
 * hero and authentication surfaces with fallback vector resilience.
 */
export const PhedronHeroLogo: React.FC<PhedronHeroLogoProps> = ({
  className = 'h-24 w-24',
}) => {
  const [failed, setFailed] = useState(false);

  if (failed) {
    return <PhedronFallbackSvg className={className} />;
  }

  return (
    <div className={`relative overflow-hidden rounded-xl bg-[#080f14] shrink-0 ${className}`}>
      <img
        src={PHEDRON_LOGO_SRC}
        alt="Phedron geometric wireframe emblem"
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className="h-full w-full object-contain scale-[1.18]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 shadow-[inset_0_0_24px_10px_#080f14]"
      />
    </div>
  );
};

interface PhedronWireframeBackdropProps {
  className?: string;
}

/**
 * Subdued architectural wireframe network with vertex nodes and minimal dispersion
 * trails intended strictly for dark near-black / petrol brand canvases.
 */
export const PhedronWireframeBackdrop: React.FC<PhedronWireframeBackdropProps> = ({
  className = '',
}) => {
  return (
    <svg
      viewBox="0 0 960 360"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      preserveAspectRatio="xMaxYMid slice"
      className={`pointer-events-none select-none rtl:-scale-x-100 ${className}`}
      aria-hidden="true"
    >
      <defs>
        <radialGradient id="phedron-aqua-glow" cx="76%" cy="46%" r="44%">
          <stop offset="0%" stopColor="#22D3EE" stopOpacity="0.22" />
          <stop offset="55%" stopColor="#0E7490" stopOpacity="0.08" />
          <stop offset="100%" stopColor="#060A0F" stopOpacity="0" />
        </radialGradient>
      </defs>

      <rect width="960" height="360" fill="url(#phedron-aqua-glow)" />

      {/* Subdued structural wireframe polyhedron & grid lines */}
      <g stroke="#22D3EE" strokeOpacity="0.22" strokeWidth="1">
        <polygon points="730,42 848,108 848,242 730,310 612,242 612,108" />
        <polygon points="730,86 808,132 808,220 730,266 652,220 652,132" strokeOpacity="0.16" />
        <line x1="730" y1="42" x2="730" y2="310" strokeOpacity="0.16" />
        <line x1="612" y1="108" x2="848" y2="242" strokeOpacity="0.16" />
        <line x1="848" y1="108" x2="612" y2="242" strokeOpacity="0.16" />
        <polyline points="420,270 520,190 612,242" strokeOpacity="0.14" />
        <polyline points="470,84 612,108 730,42 895,58" strokeOpacity="0.14" />
        <polyline points="520,190 652,132 730,86" strokeOpacity="0.18" />
        <polyline points="848,108 930,152 848,242 918,292" strokeOpacity="0.14" />
      </g>

      {/* Glowing aqua vertex nodes */}
      <g fill="#67E8F9">
        <circle cx="730" cy="42" r="3" fillOpacity="0.65" />
        <circle cx="848" cy="108" r="2.6" fillOpacity="0.52" />
        <circle cx="848" cy="242" r="2.6" fillOpacity="0.58" />
        <circle cx="730" cy="310" r="2.5" fillOpacity="0.52" />
        <circle cx="612" cy="242" r="2.8" fillOpacity="0.6" />
        <circle cx="612" cy="108" r="2.8" fillOpacity="0.6" />
        <circle cx="730" cy="176" r="3.4" fill="#FFFFFF" fillOpacity="0.68" />
        <circle cx="652" cy="132" r="2" fillOpacity="0.48" />
        <circle cx="808" cy="220" r="2" fillOpacity="0.48" />
        <circle cx="520" cy="190" r="2.2" fillOpacity="0.42" />
      </g>

      {/* Subtle particle dispersion trails */}
      <g fill="#22D3EE">
        <circle cx="880" cy="86" r="1.4" fillOpacity="0.42" />
        <circle cx="904" cy="72" r="1.1" fillOpacity="0.32" />
        <circle cx="924" cy="94" r="1" fillOpacity="0.24" />
        <circle cx="892" cy="212" r="1.5" fillOpacity="0.4" />
        <circle cx="916" cy="228" r="1.1" fillOpacity="0.28" />
        <circle cx="936" cy="198" r="1" fillOpacity="0.22" />
        <circle cx="574" cy="156" r="1.2" fillOpacity="0.34" />
        <circle cx="548" cy="138" r="1" fillOpacity="0.22" />
        <circle cx="486" cy="226" r="1.2" fillOpacity="0.25" />
      </g>
    </svg>
  );
};
