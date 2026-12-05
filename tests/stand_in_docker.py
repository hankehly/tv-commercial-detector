"""A stand-in ``docker`` command, for tests that run ``tools/jlse-docker``.

Put first on ``PATH``, it takes Docker's place: it says every image is built
and, instead of running jlse, copies the files in the folder ``$JLSE_OUTPUTS``
names to the folder jlse writes its results to, then exits with the code in
``$JLSE_EXIT``. So the tests need neither Docker nor the image.
"""

from pathlib import Path

STAND_IN_DOCKER = """\
#!/usr/bin/env bash
# Says every image is built. docker run copies the files in $JLSE_OUTPUTS to
# the folder shared as jlse's result folder, and exits with $JLSE_EXIT.
if [[ $1 == image ]]; then
  exit 0
fi
for argument in "$@"; do
  case $argument in
    *:/join_logo_scp_trial/result/recording) results=${argument%:*} ;;
  esac
done
shopt -s nullglob
outputs=("$JLSE_OUTPUTS"/*)
[[ ${#outputs[@]} -eq 0 ]] || cp "${outputs[@]}" "$results"
exit "$JLSE_EXIT"
"""


def install_stand_in_docker(folder: Path) -> None:
    """Write the stand-in ``docker`` command to a folder.

    Parameters
    ----------
    folder : Path
        The folder to put first on ``PATH``.
    """
    command = folder / "docker"
    command.write_text(STAND_IN_DOCKER)
    command.chmod(0o755)
