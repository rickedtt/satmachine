# Legacy systemd units (not used by the desktop program)
These user units and `bin/satstation` ran the original single-folder station. Since 0.3 the
`satmachine engine` process supervises the same jobs on Linux and Windows, and
`satmachine autostart on` installs one `satmachine.service` user unit instead.
They are kept for reference and for migrating the existing station; do not install them
alongside the desktop program, and do not deploy the new code with the old deploy script.
