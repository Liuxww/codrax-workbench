"""Compatibility launcher for the sole vNext analysis CLI."""
import sys


def build_parser():
    from .vnext.cli import build_parser as parser
    return parser()


def main(argv=None):
    from .vnext.cli import main as run
    args=list(sys.argv[1:] if argv is None else argv)
    if args[:1]==['vnext']:args=args[1:]
    return run(args)
