#!/usr/bin/env python3
"""Oracle Always Free A1.Flex sniper — free GitHub Actions edition.

Runs every 5 minutes on a schedule. If the VM `polymarket-bot-paper-a1`
already exists, it exits quietly. Otherwise it retries launching an
Always Free A1.Flex instance (prefer 2 OCPU / 12 GB, fall back to smaller
Always Free combos) across AD-1, AD-2, AD-3 until a slot opens or the run
budget (~4.5 min) is spent. Next scheduled run tries again.

Costs nothing: public repo, GitHub Actions free minutes, Always Free VM.
Never upgrades the account, never spends money, never touches the existing
micro VM `polymarket-bot-paper`.
"""

import os
import sys
import time

import oci

INSTANCE_NAME = "polymarket-bot-paper-a1"
IMAGE_ID = "ocid1.image.oc1.iad.aaaaaaaao7fql25wdxf7vjryp7zerzwi4kpe3fefcsw62k4rhuqsbdovguoq"  # Canonical Ubuntu 24.04 aarch64
SUBNET_ID = "ocid1.subnet.oc1.iad.aaaaaaaaynpb2v55gbkwqonhqmyzy5hs4y323gtjgwaho5is47srmyllo6ca"  # subnet-20220519-1108
SSH_PUBLIC_KEY = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQDMzAyt3ubZ4ZNKzrH3ezpzxJWEgLSHBctaOjo3VzslXC63wm9QtJW5lJ2bCmVgeWEMmGWH1X4+ohlGJPgCEBt6LpZxoeSa+etG9jaYZX50PO5wHtCKBfeO3wBO5c97pzdgdEGgI5Wv6ci39vwiiq9zesHwuVKjzHQBX9LpjtmPe98SX6h9242/KWvFnP9yC3JlsuetNULc61+kfiDIqp4VQlkug06hWugNiObedB9NS+iXRAQN04qmHcqWipLs5EFl75+SauRYGxA8FfFlHqsBcInu09mT0KSTIZdA1/aUKzPC0RU1WbFbQi3hb570LQL/xsbTWZiJChRimGz/SSjn ssh-key-2026-12-03"

# (ocpus, memory_gb) in preference order — all inside the Always Free allowance.
SHAPES = [(2, 12), (1, 6), (1, 12), (2, 6)]
ADS = ["CQKO:US-ASHBURN-AD-1", "CQKO:US-ASHBURN-AD-2", "CQKO:US-ASHBURN-AD-3"]
RUN_BUDGET_SECONDS = 270  # leave headroom inside the 5-minute schedule


def build_config():
    key_pem = os.environ["OCI_PRIVATE_KEY"]
    key_path = "/tmp/oci_api_key.pem"
    with open(key_path, "w") as f:
        f.write(key_pem)
    os.chmod(key_path, 0o600)
    return {
        "user": os.environ["OCI_USER"],
        "key_file": key_path,
        "fingerprint": os.environ["OCI_FINGERPRINT"],
        "tenancy": os.environ["OCI_TENANCY"],
        "region": os.environ.get("OCI_REGION", "us-ashburn-1"),
    }


def already_exists(client, compartment_id):
    instances = client.list_instances(compartment_id).data
    for inst in instances:
        if inst.display_name == INSTANCE_NAME and inst.lifecycle_state not in ("TERMINATED", "TERMINATING"):
            return inst
    return None


def try_launch(client, compartment_id, ad, ocpus, memory_gb):
    details = oci.core.models.LaunchInstanceDetails(
        availability_domain=ad,
        compartment_id=compartment_id,
        display_name=INSTANCE_NAME,
        shape="VM.Standard.A1.Flex",
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
            ocpus=ocpus, memory_in_gbs=memory_gb
        ),
        source_details=oci.core.models.InstanceSourceViaImageDetails(
            image_id=IMAGE_ID, boot_volume_size_in_gbs=50
        ),
        create_vnic_details=oci.core.models.CreateVnicDetails(
            subnet_id=SUBNET_ID, assign_public_ip=True
        ),
        metadata={"ssh_authorized_keys": SSH_PUBLIC_KEY},
    )
    return client.launch_instance(details).data


def main():
    config = build_config()
    oci.config.validate_config(config)
    compartment_id = config["tenancy"]
    client = oci.core.ComputeClient(config)

    existing = already_exists(client, compartment_id)
    if existing:
        print(f"ALREADY_EXISTS id={existing.id} state={existing.lifecycle_state}")
        return 0

    deadline = time.time() + RUN_BUDGET_SECONDS
    attempt = 0
    while time.time() < deadline:
        attempt += 1
        for ad in ADS:
            for ocpus, memory_gb in SHAPES:
                if time.time() >= deadline:
                    break
                try:
                    inst = try_launch(client, compartment_id, ad, ocpus, memory_gb)
                    print(f"LAUNCHED attempt={attempt} ad={ad} shape={ocpus}/{memory_gb} id={inst.id}")
                    # Wait until RUNNING (up to ~4 min), then report the public IP.
                    oci.wait_until(
                        client, client.get_instance(inst.id),
                        "lifecycle_state", "RUNNING",
                        max_wait_seconds=240, succeed_on_not_found=False,
                    )
                    vnic_client = oci.core.VirtualNetworkClient(config)
                    attachments = client.list_vnic_attachments(compartment_id, instance_id=inst.id).data
                    for att in attachments:
                        vnic = vnic_client.get_vnic(att.vnic_id).data
                        print(f"RUNNING id={inst.id} ad={ad} shape={ocpus}OCPU/{memory_gb}GB public_ip={vnic.public_ip} private_ip={vnic.private_ip}")
                    print("SUCCESS")
                    return 0
                except oci.exceptions.ServiceError as e:
                    msg = (e.message or "").lower()
                    if "out of host capacity" in msg or e.status in (429, 500):
                        print(f"NO_CAPACITY attempt={attempt} ad={ad} shape={ocpus}/{memory_gb} status={e.status}")
                        continue
                    print(f"ERROR attempt={attempt} ad={ad} shape={ocpus}/{memory_gb} status={e.status} message={e.message}")
                    return 2
                except Exception as e:  # network blip etc. — retry next round
                    print(f"RETRYABLE attempt={attempt} ad={ad} shape={ocpus}/{memory_gb} error={e}")
                    continue
        remaining = deadline - time.time()
        if remaining > 10:
            print(f"ROUND_DONE attempt={attempt} sleeping 60s (remaining={int(remaining)}s)")
            time.sleep(min(60, remaining - 5))
    print("NO_CAPACITY_THIS_RUN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
