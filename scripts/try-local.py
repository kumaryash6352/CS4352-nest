#!/usr/bin/env python3
"""Run the Nest experiment using a new local Debian guest."""
import hashlib
import io
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

import pycdlib


ROOT = Path(__file__).resolve().parent.parent
KERNELS = ROOT / "repacss/2026-11-06/kernels-188918"
DEBIAN_IMAGE = "debian-11-genericcloud-amd64-20260821-2577.qcow2"
DEBIAN_URL = f"https://cloud.debian.org/images/cloud/bullseye/20260821-2577/{DEBIAN_IMAGE}"
DEBIAN_SHA512 = (
    "eca21286cadc03444eba75c35c30869707c39867b7cd4a78fa315a021243e21898d"
    "2675f5de2c5d8bd1e33753d01a7364cd1f479dbcbd7ea83d72612219ffda5"
)
GCC_ARCHIVE = "gcc-9.3.0.tar.gz"
GCC_URL = f"https://gcc.gnu.org/pub/gcc/releases/gcc-9.3.0/{GCC_ARCHIVE}"
GCC_SHA256 = "5258a9b6afe9463c2e56b9e8355b1a4bee125ca828b8078f910303bc2ef91fa6"
VARIANTS = ("cfs", "nest")


def matches(path, algorithm, expected):
    if not path.is_file():
        return False
    with path.open("rb") as file:
        digest = hashlib.new(algorithm)
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest() == expected


def fetch(cache, url, algorithm, expected):
    destination = cache / url.rsplit("/", 1)[-1]
    if matches(destination, algorithm, expected):
        return destination
    print(f"Downloading {destination.name}")
    with NamedTemporaryFile(dir=cache, prefix=".download-", delete=False) as download:
        temporary = Path(download.name)
    try:
        subprocess.run(
            ["curl", "--fail", "--location", "--silent", "--show-error",
             "--connect-timeout", "20", "--max-time", "600", "--retry", "2",
             "--output", temporary, url],
            check=True,
        )
        if not matches(temporary, algorithm, expected):
            raise ValueError(f"Checksum mismatch for {destination.name}")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def gcc_inputs(cache):
    bundled = (ROOT / "sources/nest-artifact/configure-dacapo-nas/software"
               / "phoronix_build/build-gcc-1.2.0" / GCC_ARCHIVE)
    archive = bundled if matches(bundled, "sha256", GCC_SHA256) else fetch(
        cache, GCC_URL, "sha256", GCC_SHA256,
    )
    with tarfile.open(archive) as source:
        checksum_file = source.extractfile("gcc-9.3.0/contrib/prerequisites.sha512")
        checksums = checksum_file.read().decode().splitlines()
    prerequisites = []
    for line in checksums:
        digest, filename = line.split()
        url = f"https://gcc.gnu.org/pub/gcc/infrastructure/{filename}"
        prerequisites.append(fetch(cache, url, "sha512", digest))
    return [archive, *prerequisites]


def make_seed():
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", "guest-key"], check=True)
    key = Path("guest-key.pub").read_text().strip()
    user_data = f"""#cloud-config
hostname: nest-local
users:
  - name: researcher
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    ssh_authorized_keys:
      - {key}
ssh_pwauth: false
"""
    seed = pycdlib.PyCdlib()
    seed.new(interchange_level=3, joliet=3, vol_ident="cidata")
    for name, content in [
        ("user-data", user_data),
        ("meta-data", "instance-id: nest-local\nlocal-hostname: nest-local\n"),
    ]:
        data = content.encode()
        iso_path = f"/{name.upper().replace('-', '_')};1"
        seed.add_fp(io.BytesIO(data), len(data), iso_path=iso_path, joliet_path=f"/{name}")
    seed.write("seed.iso")
    seed.close()


class Guest:
    user = "researcher@127.0.0.1"

    def __init__(self, label, kernel=None):
        self.label = label
        self.console = Path(f"{label}-console.log")
        self.qmp_path = f"{label}.sock"
        self.command = [
            "qemu-system-x86_64", "-machine", "q35", "-accel", "tcg,thread=multi",
            "-cpu", "max", "-smp", "4,sockets=2,cores=2,threads=1",
            "-m", "4096",
            "-object", "memory-backend-ram,id=mem0,size=2G",
            "-object", "memory-backend-ram,id=mem1,size=2G",
            "-numa", "node,nodeid=0,cpus=0-1,memdev=mem0",
            "-numa", "node,nodeid=1,cpus=2-3,memdev=mem1",
            "-drive", "file=guest.qcow2,format=qcow2,if=virtio",
            "-nic", "user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:0-:22",
            "-display", "none", "-serial", f"file:{self.console}", "-monitor", "none",
            "-qmp", f"unix:{self.qmp_path},server=on,wait=off",
        ]
        if kernel is None:
            self.command += ["-drive", "file=seed.iso,format=raw,if=virtio,readonly=on"]
        else:
            self.command += ["-kernel", kernel, "-append", "root=/dev/vda1 rw console=ttyS0,115200"]

    def forwarded_port(self):
        with socket.socket(socket.AF_UNIX) as monitor:
            monitor.settimeout(3)
            monitor.connect(self.qmp_path)
            with monitor.makefile("rwb") as stream:
                json.loads(stream.readline())
                stream.write(b'{"execute":"qmp_capabilities"}\n')
                stream.write(b'{"execute":"human-monitor-command","arguments":{"command-line":"info usernet"}}\n')
                stream.flush()
                while line := stream.readline():
                    reply = json.loads(line)
                    if "error" in reply:
                        raise RuntimeError(reply["error"])
                    listing = reply.get("return")
                    if isinstance(listing, str):
                        break
                else:
                    raise RuntimeError("QMP closed before reporting its forwarding port")
        match = re.search(r"TCP\[HOST_FORWARD\].*?127\.0\.0\.1\s+(\d+)", listing)
        if not match:
            raise RuntimeError(f"QEMU did not report an SSH forwarding port:\n{listing}")
        return match[1]

    def __enter__(self):
        print(f"Booting {self.label} (console: {self.console})")
        with Path(f"{self.label}-qemu.log").open("wb") as log:
            self.process = subprocess.Popen(
                self.command, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            )
        try:
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    break
                if self.console.exists() and b"Kernel panic" in self.console.read_bytes():
                    raise RuntimeError(f"{self.label} panicked; see {self.console}")
                if Path(self.qmp_path).exists():
                    port = self.forwarded_port()
                    self.options = [
                        "-F", "/dev/null", "-i", "guest-key", "-o", "IdentitiesOnly=yes",
                        "-o", "BatchMode=yes", "-o", "ConnectTimeout=3",
                        "-o", "StrictHostKeyChecking=accept-new",
                        "-o", "UserKnownHostsFile=known_hosts",
                        "-o", f"HostKeyAlias={self.label}", "-o", f"Port={port}",
                    ]
                    probe = self.ssh("true", check=False, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
                    if probe.returncode == 0:
                        return self
                time.sleep(2)
            raise RuntimeError(f"{self.label} SSH did not become ready; see {self.console}"
                               f" and {self.label}-qemu.log")
        except BaseException:
            self.stop()
            raise

    def ssh(self, command, **options):
        options.setdefault("check", True)
        return subprocess.run(["ssh", "-n", *self.options, self.user, command], **options)

    def copy(self, *paths, check=True):
        subprocess.run(["scp", "-q", "-r", *self.options, *paths], check=check)

    def stop(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        Path(self.qmp_path).unlink(missing_ok=True)

    def __exit__(self, kind, error, traceback):
        try:
            if self.process.poll() is None:
                self.ssh("sudo systemctl poweroff --no-block", check=False)
            status = self.process.wait(timeout=60)
            if not kind and status:
                raise RuntimeError(f"{self.label} exited with QEMU status {status}")
        finally:
            self.stop()


def provision(image, inputs):
    make_seed()
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2",
                    "-b", image, "guest.qcow2", "16G"], check=True)
    with Guest("provision") as guest:
        guest.ssh("cloud-init status --wait")
        print("Installing GCC configure dependencies in the Debian guest")
        with Path("provision-packages.log").open("wb") as log:
            guest.ssh(
                "set -eu; "
                "printf '%s\\n' 'deb https://deb.debian.org/debian bullseye main' "
                "'deb [check-valid-until=no] https://archive.debian.org/debian-security bullseye-security main' "
                "| sudo tee /etc/apt/sources.list.d/nest-local.list >/dev/null; "
                "apt_options='-o Dir::Etc::sourcelist=sources.list.d/nest-local.list"
                " -o Dir::Etc::sourceparts=- -o Acquire::Languages=none -o Acquire::Retries=2'; "
                "sudo apt-get $apt_options update; "
                "sudo apt-get $apt_options install -y --no-install-recommends build-essential python3; "
                "dpkg-query -W gcc libc6-dev python3",
                stdout=log, stderr=subprocess.STDOUT,
            )
        guest.ssh("mkdir -p ~/nest/inputs ~/nest/evidence")
        scripts = [ROOT / "scripts" / name for name in [
            "finalize-guest.sh", "run-workload.py", "verify-activation.sh",
        ]]
        guest.copy(*inputs, *scripts, f"{guest.user}:nest/inputs/")
        print("Preparing one verified GCC source tree for both kernels")
        with Path("provision-gcc.log").open("wb") as log:
            prereqs = " ".join(shlex.quote(path.name) for path in inputs[1:])
            guest.ssh(
                f"set -eu; cd ~/nest; tar -xzf inputs/{GCC_ARCHIVE}; "
                f"cd gcc-9.3.0; for file in {prereqs}; do mv ../inputs/\"$file\" .; done; "
                "./contrib/download_prerequisites; cd ..; tar -cf inputs/gcc-prepared.tar gcc-9.3.0; "
                "rm -rf gcc-9.3.0; bash inputs/finalize-guest.sh",
                stdout=log, stderr=subprocess.STDOUT,
            )


def main(scratch, output):
    os.chdir(scratch)
    cache = scratch / "downloads"
    cache.mkdir()
    checksums = [line.split() for line in (KERNELS / "kernel-sha256.txt").read_text().splitlines()]
    kernels = {Path(name).name: digest for digest, name in checksums}
    for variant in VARIANTS:
        name = f"bzImage-{variant}"
        if not matches(KERNELS / name, "sha256", kernels[name]):
            raise ValueError(f"Missing or mismatched prebuilt kernel: {KERNELS / name}")
    image = fetch(cache, DEBIAN_URL, "sha512", DEBIAN_SHA512)
    provision(image, gcc_inputs(cache))
    for phase in ("feasibility", "measure"):
        for variant in VARIANTS:
            with Guest(f"{variant}-{phase}", KERNELS / f"bzImage-{variant}") as guest:
                try:
                    guest.ssh(
                        f"set -eu; uname -r; "
                        f"bash ~/nest/inputs/verify-activation.sh {variant} 0-3; "
                        f"cat ~/nest/evidence/activation-{variant}.txt; "
                        f"python3 ~/nest/inputs/run-workload.py {variant} --cpu-list 0-3 --phase {phase}"
                    )
                finally:
                    guest.copy(f"{guest.user}:nest/results", f"{guest.user}:nest/evidence", output,
                               check=False)
    results = output / "results"
    (results / "experiment.json").write_text(json.dumps({
        "accelerator": "tcg", "vcpus": 4, "sockets": 2, "cores_per_socket": 2,
        "threads_per_core": 1, "ram_gib": 4, "numa_nodes": 2,
        "debian_image": DEBIAN_IMAGE, "kernel_sha256": kernels,
        "qemu_version": subprocess.check_output(
            ["qemu-system-x86_64", "--version"], text=True,
        ).splitlines()[0],
    }, indent=2) + "\n")
    subprocess.run(
        [sys.executable, ROOT / "scripts/plot-results.py", results / "measurements.csv",
         "--output-dir", output / "figures"],
        check=True,
    )
    print(f"Measurements: {results / 'measurements.csv'}")
    print(f"Comparison plot: {output / 'figures/comparison.png'}")


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"{error}\nSee the logs in {sys.argv[2]}.") from error
