"""Display the extracted text and column positions of a supplier PDF."""
from argparse import ArgumentParser
from pathlib import Path

from pypdf import PdfReader


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--mode", choices=("layout", "plain"), default="layout")
    args = parser.parse_args()
    reader = PdfReader(args.pdf)
    for number, page in enumerate(reader.pages, 1):
        lines = (page.extract_text(extraction_mode=args.mode) or "").splitlines()
        width = max(map(len, lines), default=0)
        print(f"\nPage {number}")
        print("  " + "".join(str(index // 10 % 10) if index % 10 == 0 else " " for index in range(width)))
        print("  " + "".join(str(index % 10) for index in range(width)))
        for line in lines:
            print("| " + line)


if __name__ == "__main__":
    main()
