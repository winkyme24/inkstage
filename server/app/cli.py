import argparse


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="inkstage",
        description="Inkstage backend. Management commands are not implemented yet.",
    )
    parser.parse_args()
    parser.print_help()


if __name__ == "__main__":
    main()
