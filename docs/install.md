# Installing Kerniq

Kerniq is a Python package (`src/Kerniq`). The core is the CLI and the MCP
server. Installation uses a project `.venv`. It does not use sudo and it does
not install into a distribution Python (Debian/Ubuntu PEP 668). Base plugins
are optional.

## 1. Workstation (recommended)

```bash
bash scripts/install.sh A    # CLI, MCP, and the four base plugins
bash scripts/install.sh C    # CLI and MCP only
```

```powershell
scripts\install.bat A
scripts\install.bat C
```

`B` asks which of `web_ui`, `plugin_manager`, `skill_manager`, and
`context_compact` to copy from `optional/base/` into `plugins/`. Without a
terminal the installer chooses `C` unless `KERNIQ_INSTALL_OPTION` is set.
`KERNIQ_PLUGINS=web_ui,skill_manager` selects names for option `B`.

A terminal asks three things before it installs, and none of them is forced:

1. Base plugins (`A`, `B`, or `C`).
2. A settings database. Enter skips it. Settings then stay in JSON files. Yes looks for SQLite, MySQL, or PostgreSQL and asks for the login only when that engine needs one.
3. On Linux only, server mode. The prompt does not recommend yes or no. Enter means no. `--server` and `--no-server` answer without asking. Windows and macOS are not asked.

Release files that only clone the repository, then run this installer:

| File | How to start it |
|------|-----------------|
| `Kerniq-Setup-Windows.msi` | Windows web installer. Git for Windows is required. |
| `Kerniq-Setup-Linux.run` | `bash Kerniq-Setup-Linux.run` |
| `kerniq-setup_0.1.12_all.deb` | Installs `/usr/bin/kerniq-setup` and does not clone as root. |
| `Kerniq-Setup-macOS.command` | `bash Kerniq-Setup-macOS.command` |

Checksums and signatures are in the English [README](../README.md). `scripts/packaging/sign_release.sh` writes `SHA256SUMS`.

The same program is `scripts/install_core.py`. The shell and PowerShell
scripts only find Python 3.11+ and then call it. If Linux or macOS has no
such Python, `install.sh` downloads a private CPython into
`.kerniq/runtime` (needs `curl` and `tar`, not root). `KERNIQ_NO_DOWNLOAD=1`
skips that download. `KERNIQ_PYTHON` forces one interpreter.

Do not set `KERNIQ_SYSTEM_PYTHON=1` unless you accept installing into that
interpreter. On Debian and Ubuntu that fails, and sudo does not make it
succeed.

A hand install:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m Kerniq plugins install-defaults
```

`pip install -e ".[dev,mcp]"` still works. `mcp` is already a core dependency.
`dev` is pytest, ruff, and mypy. `mysql` is PyMySQL for server mode.

## 2. Offline machine

Two things need a network on a normal install: the private Python download and
`pip install` of the dependencies. Both can be pre-staged:

1. Copy a CPython build (for example
   `cpython-3.x-<triple>-install_only.tar.gz` from
   `astral-sh/python-build-standalone`) into `.kerniq/runtime/python/`.
2. Build the `.venv` on a machine with a network and copy it along with the
   source tree.
3. A copied `.venv` is not portable — see below.

### Portable virtualenv

`pyvenv.cfg` remembers the base interpreter and editable installs remember the
project directory. After a copy, re-point them:

```bash
python scripts/venv_relocate.py <venv-dir> <base-python-dir> <old-root> <new-root>
```

Example — a venv built on a Windows host and moved into a VM image:

```powershell
python scripts\venv_relocate.py .venv C:\Kerniq\.kerniq\runtime\python E:\Kerniq C:\Kerniq
```

The script rewrites `pyvenv.cfg` (`home`, `executable`) and every `*.pth` /
`__editable__*` file under `site-packages`, keeping the separator style of each
match. Both Windows and Unix layouts are handled.

## 3. Virtual machine image

When the target is a disk image (qcow2, etc.) that is not running yet, mount it
on the host and place the tree next to the existing one:

```bash
# host side
qemu-img create -f qcow2 kerniq-linux.qcow2 40G
# mount the image, unpack the build, drop in the runtime and a relocated .venv
python scripts/venv_relocate.py .venv /mnt/vmwin/Kerniq/.kerniq/runtime/python \
    E:/Kerniq /mnt/vmwin/Kerniq
```

For Windows images the NTFS partition usually carries the dirty flag after an
ungraceful stop; clear it before a read-write mount:

```bash
ntfsfix -d /dev/nbd0p2
```

A `qemu-nbd` client cannot connect while the domain holds the write lock, so
stop the domain first (`virsh destroy` or `virsh shutdown`).

### Server mode

Inside the guest, start Kerniq as a server so remote consoles can reach it:

```bash
kerniq server init            # creates the storage/database
kerniq server key             # prints the API key remote consoles send
kerniq plugins set plugin_web_ui -s host 0.0.0.0 -s server_mode true
kerniq plugins ui             # or: python -m Kerniq plugins ui
```

`server_mode` forces the bind address to `0.0.0.0` after a restart. See
[cli.md](cli.md) for `server show`, `server key --rotate`, and `server db`.

## 4. Verifying an install

```bash
python -m Kerniq --version
python -m Kerniq plugins validate
```

`plugins validate` writes missing component defaults and rejects values the
schema does not allow; it is the quickest way to confirm a fresh install is
wired up correctly.