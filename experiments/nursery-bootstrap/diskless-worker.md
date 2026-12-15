# Diskless, opt-in compute worker

Status: design only; not installed or accepted. Additive to the portable
Nursery bootstrap. A worker is disposable; the boot/storage server and the
owner's Windows installation are not.

## Initial design

- Boot a signed, pinned iPXE USB image using the firmware's one-time boot menu,
  with the existing LAN DHCP service providing an ordinary IP address. The
  USB bootstrap points to an operator-configured boot server. Do not install
  a second DHCP service on the household LAN, modify its router or flash
  firmware. Later, native PXE/UEFI HTTP boot is an optional upgrade after
  verifying firmware and network support.
- A separately built, minimal Linux worker image contains the kernel,
  initramfs, compressed immutable root, worker runtime and verification
  material. Load the root into RAM with a bounded tmpfs/overlay for writes.
  Pin the boot release and authenticate its manifest with a trust anchor
  independent of the served artifacts. Use authenticated transport and a
  verified Secure Boot chain where supported; fail closed on verification
  failure. A checksum served alongside an untrusted image is insufficient.
  The exact live-image/initramfs and Secure Boot implementation must be tested.
- No installer, partitioner, automounter, host-disk swap, hibernation,
  filesystem repair or Windows volume mounts. Do not alter internal disks,
  boot entries, firmware security settings or default Windows boot order.
  Deny raw block-device access to workload users/VMs. Check that disk
  exclusions apply during early boot as well as after systemd starts.
  First hardware test: disconnect internal disks if feasible, or use a
  separately verified image that cannot write to them; inspect the boot
  environment before admitting a workload. Reboot into Windows by selecting
  its existing boot path.
- The stable infrastructure server hosts versioned images and model artifacts.
  The compute worker has a narrowly scoped identity, read-only model access,
  quota-limited per-worker artifact storage, and volatile job scratch.
  Do not share server home directories, credentials, the server root or
  privileged sockets. Use authenticated encrypted storage access where
  supported; for NFS use authenticated exports and root squashing, not
  unauthenticated LAN trust or a blanket writable export. Separate trusted
  networked worker host from any untrusted offline workload VMs.
- Fetch large artifacts on demand into bounded RAM cache, verify content
  digests, and retain the durable job records and outputs on the infrastructure
  server. Neither root filesystem writes nor service-account passwords need
  persist on the desktop. Per-worker short-lived enrollment is a separate,
  explicit trust decision; no keys or tunnel credentials embedded in images.
  Boot/storage outages prevent new enrollment or jobs; admitted offline work
  may finish locally, with bounded result staging and no automatic replay of
  uncertain operations.

## Hardware admission

The proposed 32 GiB legacy-GPU desktop class is useful for CPU work,
parallel test/build jobs, and small-model inference. GTX 970 is Maxwell,
compute capability 5.2, with nominal 4 GB VRAM. NVIDIA R580 is the last
driver family supporting that architecture; CUDA 12.x is the last toolkit
generation that can compile for it. Use a tested compatible kernel, driver
and inference binary, with an independent CPU-only boot profile. Do not
assume all current runtimes support Maxwell or that an advertised model fits
GPU memory. Confirm driver detection, actual residency, output correctness,
throughput and power before scheduling GPU jobs. The modern RTX remains the
primary inference provider. A desktop in Windows mode is not an available
Linux worker; reboots require owner coordination.

Measure installed memory, physical cores, available diskless RAM after the
image is loaded, Ethernet throughput, server storage capacity and available
GPU memory. Admit workers conservatively and enforce aggregate limits. Start
with one low-resource test job; no idle VM allocation. Do not increase load
until the base machine and infrastructure remain responsive.

## Ansible and release boundaries

Future additive roles: `worker_image_build` (offline build and signing
manifest); `boot_artifact_server` (read-only versioned publication);
`worker_storage` (scoped access and quotas); `worker_enrollment` (identity,
heartbeat and bounded job admission); `worker_gpu` (optional pinned
hardware-specific profile); `worker_acceptance` (read-only tests). Build in
an isolated environment, not on the only working control host. Keep site
addresses, account bindings, secrets and hardware identifiers in private
inventory. Do not place weights or signing private keys in Git. Publish a
small manifest referencing image and model hashes. Keep known-good versions
available; promote only after acceptance.

## Acceptance

1. Boot a disposable virtual machine with no local disk using the exact
   image and bootstrap path. Prove image verification fails for changed
   artifacts and that a reboot discards overlay writes.
2. Test with a synthetic Windows-like sentinel disk attached: no mounts,
   swap, partition or byte changes before and after jobs and reboot. Verify
   the guest cannot access the server's private paths or other workers'
   writable storage. Reject forged worker IDs, missing/expired enrollment
   and unapproved artifact destinations.
3. Measure actual desktop boot, model fetch, cache use, CPU test and optional
   GPU inference. Verify result persistence, disconnect behavior, duplicate
   request handling and cleanup. Confirm the owner can boot Windows normally
   afterward. Report exact versions, receipts and measured performance.
4. Repeat from clean RAM boot and a different compatible machine. Do not
   advertise bare-metal boot, storage or GPU acceptance before observed
   tests succeed.

References:
- https://ipxe.org/download
- https://ipxe.org/secboot
- https://developer.nvidia.com/cuda/gpus/legacy
- https://developer.nvidia.com/blog/?p=102958
