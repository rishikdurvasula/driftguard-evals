"""Compare two private native JSON artifacts without displaying tool payloads."""

import argparse

from driftguard_evals.integrations.tau import compare_external_runs, read_tau_results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for side in ("baseline", "candidate"):
        parser.add_argument(side)
        parser.add_argument(f"--{side}-revision", required=True)
        parser.add_argument(f"--{side}-state")
    args = vars(parser.parse_args())
    runs = [
        read_tau_results(
            args[side], revision=args[side + "_revision"], state=args[side + "_state"]
        )
        for side in ("baseline", "candidate")
    ]
    for row in compare_external_runs(*runs):
        print(row.model_dump_json())


if __name__ == "__main__":
    main()
