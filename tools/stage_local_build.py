"""Assemble a private, relocatable Windows play folder from the player's local build and inputs."""
import argparse
import hashlib
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile


REPO = Path(__file__).resolve().parents[1]
TITLE = "BCES00008"
ELF_SHA256 = "f8da164d6a2b5baf9b71f5b8cad3f8d1cec01ec6be182f093cf59babe5d520ab"
DLLS = ("avcodec-63.dll", "avutil-61.dll", "swresample-7.dll")


def reject_links(folder, names):
    for name in names:
        child = Path(folder, name)
        attrs = getattr(child.lstat(), "st_file_attributes", 0)
        if child.is_symlink() or attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Expected a self-contained data tree, found a link at {child}")
    return []


def stage(exe, elf, disc, hdd0, flash, destination):
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"Choose a new play folder: {destination}")
    game_install = hdd0 / "game" / TITLE
    fonts = flash / "data/font"
    trees = {disc / "PS3_GAME": "vfs/bdvd/PS3_GAME", game_install: f"vfs/dev_hdd0/game/{TITLE}",
             fonts: "vfs/dev_flash/data/font"}
    files = {exe: "bin/WarhawkRecomp.exe", elf: "inputs/EBOOT-0150.elf",
             disc / "PS3_DISC.SFB": "vfs/bdvd/PS3_DISC.SFB",
             REPO / "launcher/play.ps1": "launcher/play.ps1",
             REPO / "tools/preflight.ps1": "tools/preflight.ps1"}
    files.update({exe.parent / name: f"bin/{name}" for name in DLLS})
    for source in trees:
        if not source.is_dir():
            raise FileNotFoundError(source)
        if destination.is_relative_to(source.resolve()):
            raise ValueError(f"Destination is inside copied data: {source}")
    for source in files:
        if not source.is_file():
            raise FileNotFoundError(source)
    with elf.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ELF_SHA256:
            raise ValueError("ELF fingerprint differs from BCES00008 update 01.50")
    # The final name becomes visible only after preflight succeeds. A failed
    # attempt removes only its own temporary files.
    with tempfile.TemporaryDirectory(prefix=".warhawk-stage-", dir=destination.parent) as temp:
        package = Path(temp) / "package"
        for source, relative in files.items():
            target = package / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        for source, relative in trees.items():
            shutil.copytree(source, package / relative, ignore=reject_links)
        for relative in ("vfs/dev_hdd1", "vfs/cwd"):
            (package / relative).mkdir()
        subprocess.run(["pwsh", "-NoProfile", "-File", str(package / "launcher/play.ps1"),
                        "-PackageRoot", str(package), "-CheckOnly"], check=True)
        package.rename(destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name, help_text in [
        ("exe", "locally built WarhawkRecomp.exe with its three FFmpeg DLLs alongside"),
        ("elf", "decrypted 01.50 ELF from your own copy"),
        ("disc", "disc root containing PS3_GAME and PS3_DISC.SFB"),
        ("hdd0", "installed dev_hdd0 containing the updated title"),
        ("flash", "dev_flash containing data/font"),
        ("destination", "new private play folder inside an existing directory"),
    ]:
        parser.add_argument(f"--{name}", type=Path, required=True, help=help_text)
    try:
        print(stage(**vars(parser.parse_args())))
    except (OSError, ValueError, shutil.Error, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
