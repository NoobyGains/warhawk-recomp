# Security policy

## Reporting

Please report problems privately through the repository's [Report a vulnerability](https://github.com/NoobyGains/warhawk-recomp/security/advisories/new) form. Only maintainers can see these reports. Do not open a public issue for them.

Use the same private form for:

- a security problem in the port, the launcher or the build scripts (for example unsafe handling of files, paths or network traffic);
- game material that was published here by accident (game files, decrypted programs, lifted or decompiled code, extracted assets, keys). It will be removed and purged from the history;
- a code of conduct report (start the title with "Code of conduct").

## What to expect

A maintainer will acknowledge the report as soon as they can and keep you updated while it is handled. This is a volunteer fan project, so there is no fixed response time.

## Scope

The port's own code: the numbered toolkit patches in `patches/`, the scripts in `tools/` and `launcher/`, and the documentation. Problems in ps3recomp itself belong upstream at [sp00nznet/ps3recomp](https://github.com/sp00nznet/ps3recomp). The network code stays on the local machine (loopback) unless a player turns online play on.
