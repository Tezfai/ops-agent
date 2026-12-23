"""Print the reviewed grant set for two pre-existing PostgreSQL service roles."""
import argparse

from ops_agent.runtime_access import grants


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-role", required=True)
    parser.add_argument("--worker-role", required=True)
    args = parser.parse_args()
    try:
        print(grants(args.api_role, args.worker_role))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
