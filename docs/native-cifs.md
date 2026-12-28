# Native SMB/CIFS on the Geniatech vendor kernel

`mount error: cifs filesystem not supported by the system` means the running
kernel does not currently provide the CIFS filesystem. A package mirror's
location does not affect that kernel feature. `cifs-utils` supplies the mount
helper; it does not supply a driver for an arbitrary vendor kernel.

Check the board before entering mount credentials:

```sh
uname -r
grep cifs /proc/filesystems
sudo modprobe cifs
zcat /proc/config.gz | grep CONFIG_CIFS
```

PiVAC's mount wizard performs a prerequisite check and attempts to load an
available module. If support is unavailable, it stops before credential prompts
or fstab changes. Existing saved settings are retained.

## Matching vendor source

The examined XPI-3566-ZERO image runs Linux 5.10.160, built with the Arm
10.3-2021.07 GCC 10.3.1 toolchain. Its configuration has modules enabled and
CIFS disabled. The `xpz3566-debian11-20240515-sdk` archive contains a 5.10.160
kernel source tree and that compiler.

For a module build, use the running board's saved kernel configuration and
matching vendor source/compiler. Check the generated kernel release, module
architecture, version magic and dependencies. Do not substitute a module from
a generic Debian or Raspberry Pi kernel.

An isolated build can add `CONFIG_CIFS=m` and the dependencies selected by
Kconfig. Keep the rest of the running configuration unchanged. A symbol-producing
kernel build supplies the exported-symbol information used when linking modules.
Build the required dependencies as well as CIFS; on this configuration MD4 is
an additional module. Modern SMB support does not require enabling legacy
SMB1 or weak legacy password support.

Building a kernel for symbol information does not itself install or flash it.
If compatible loadable modules are available, the boot image can remain in place.
After installing matching modules, run `depmod`, load CIFS, and check that
`/proc/filesystems` lists it before retrying the mount wizard.

## Public installer behavior

The installer does not flash firmware or install an unverified kernel module.
Kernel modules are tied to the kernel/build they target; matching only the board
name is insufficient. The entered SMB connection details remain local.

References: [Linux CIFS usage](https://docs.kernel.org/admin-guide/cifs/usage.html)
and [kernel module build documentation](https://docs.kernel.org/kbuild/modules.html).
