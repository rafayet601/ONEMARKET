"""Post-clearance single-broker smoke test, isolated from developer services."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

from isolated import approved_images, image_scan, invoke, service_config


def isolated_service(approved):
    broker = service_config(approved, "kafka")
    broker["environment"].update(
        KAFKA_LISTENERS="INTERNAL://:19092,CONTROLLER://:9093",
        KAFKA_ADVERTISED_LISTENERS="INTERNAL://kafka:19092",
        KAFKA_LISTENER_SECURITY_PROTOCOL_MAP="INTERNAL:PLAINTEXT,CONTROLLER:PLAINTEXT",
    )
    return {"services": {"kafka": broker}, "networks": {"default": {"internal": True}}}


def roundtrip():
    approved = approved_images()
    if approved is None:
        return
    run = uuid.uuid4().hex
    project = "onemarket-check-" + run
    topic = "onemarket-check-" + run
    message = json.dumps(dict(label="SYNTHETIC_REFERENCE", id=run), separators=(",", ":")).encode() + b"\n"
    with tempfile.TemporaryDirectory(prefix="onemarket-kafka-") as directory:
        definition = Path(directory) / "compose.json"
        definition.write_text(json.dumps(isolated_service(approved)))
        compose = ["compose", "-p", project, "-f", str(definition)]

        def kafka(tool, *args, payload=b""):
            return invoke(*compose, "exec", "-T", "-e", "KAFKA_HEAP_OPTS=-Xms16m -Xmx64m", "kafka",
                          f"/opt/kafka/bin/kafka-{tool}.sh", "--bootstrap-server", "localhost:19092",
                          *args, payload=payload, timeout=40)

        if invoke(*compose, "ps", "--all", "--quiet").strip():
            raise ValueError("refusing to reuse existing project")
        print("Isolated Kafka smoke project", project, flush=True)
        try:
            invoke(*compose, "up", "--detach", "--no-build", "--wait", "--wait-timeout", "180", "kafka", timeout=240)
            kafka("broker-api-versions")
            kafka("topics", "--create", "--topic", topic, "--partitions", "1", "--replication-factor", "1")
            try:
                kafka("console-producer", "--topic", topic, "--sync", "--command-property", "acks=all",
                      payload=message)
                actual = kafka("console-consumer", "--topic", topic, "--partition", "0",
                               "--offset", "earliest", "--timeout-ms", "15000", "--max-messages", "1")
                if actual != message:
                    raise ValueError("Kafka payload missing or changed")
            finally:
                kafka("topics", "--delete", "--topic", topic)
        finally:
            # Only this fresh project and its anonymous image volumes.
            invoke(*compose, "down", "--volumes", "--timeout", "10", timeout=45)
    print("Verified one synthetic Kafka record with acks=all in a disposable single-broker project")


if __name__ == "__main__":
    try:
        roundtrip()
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as err:
        sys.exit(f"Kafka integration refused: {err}")
