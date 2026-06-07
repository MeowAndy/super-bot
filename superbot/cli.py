"""Top-level command line interface for super-bot."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from .control.__main__ import build_parser as build_control_parser
from .control.__main__ import main as control_main


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sb",
        description="Super-bot command line tools.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    run_parser = subparsers.add_parser(
        "run",
        help="Run the local super-bot control server.",
        description="Run the local super-bot control server.",
    )
    run_parser.set_defaults(command="run")
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        build_parser().print_help()
        return
    if args[0] in {"-h", "--help"}:
        build_parser().parse_args(args)
        return
    if args[0] == "run":
        control_args = args[1:]
        if any(arg in {"-h", "--help"} for arg in control_args):
            build_control_parser(prog="sb run").parse_args(control_args)
            return
        control_main(control_args, prog="sb run")
        return
    build_parser().error(f"unknown command: {args[0]}")


if __name__ == "__main__":
    main()
