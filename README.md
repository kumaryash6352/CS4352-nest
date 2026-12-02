# Nest: one-workload QEMU reproduction

## Run the comparison on REPACSS

Log in to REPACSS and run this command from any copy of the project on a cluster filesystem.

```sh
./try.sh
```

From the login node, the script requests one `zen4` task with four CPUs, 8 GiB of memory, and a 45-minute time limit. Inside a Slurm compute job it uses that job's resources. The job uses the cluster's Python 3.11 and loads the QEMU module when needed. It downloads the pinned Debian image, any missing GCC inputs, and Python and Debian packages.

The script provisions a fresh Debian guest and SSH key on compute-node scratch. It runs GCC 9.3.0 configure under the two included Linux 5.9 kernels, verifies Nest activation, runs feasibility on both kernels, then runs one warmup and three recorded trials per kernel. The CSV, logs, and Figure 5 comparison go under `.try/run.*` in the project directory. The job cleans up the guest, downloads, and environment after the run.

This portable run uses QEMU software emulation with four vCPUs and two virtual NUMA nodes. The November 6 experiment below used KVM and 64 vCPUs.

