FROM docker.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --gid 1001 appgroup && \
    useradd --uid 1001 --gid appgroup --shell /bin/bash --create-home appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY proto ./proto
COPY config ./config
COPY app ./app

RUN mkdir -p ./app/generated && \
    python -m grpc_tools.protoc \
      -I./proto \
      --python_out=./app/generated \
      --grpc_python_out=./app/generated \
      ./proto/region_profile.proto ./proto/business_profile.proto ./proto/phedron_db.proto && \
    sed -i 's/^import region_profile_pb2/from . import region_profile_pb2/' ./app/generated/*.py && \
    sed -i 's/^import business_profile_pb2/from . import business_profile_pb2/' ./app/generated/*.py && \
    sed -i 's/^import phedron_db_pb2/from . import phedron_db_pb2/' ./app/generated/*.py && \
    touch ./app/generated/__init__.py && \
    mkdir -p /etc/phedron/certs /etc/phedron/config && \
    chown -R appuser:appgroup /app /etc/phedron/certs /etc/phedron/config

USER appuser

EXPOSE 50051

CMD ["python", "-m", "app.server"]
