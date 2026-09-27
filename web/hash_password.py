"""
Generates a bcrypt hash for DASHBOARD_PASSWORD_HASH in .env.

Usage:
    python -m web.hash_password                  prompts without echo
    python -m web.hash_password "my-password"    non-interactive
"""
import getpass
import sys

import bcrypt


def main() -> None:
    password = sys.argv[1] if len(sys.argv) > 1 else getpass.getpass("Dashboard password: ")
    if not password:
        print("Password cannot be empty.", file=sys.stderr)
        raise SystemExit(1)

    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    print("\nAdd this to your .env file:\n")
    print(f"DASHBOARD_PASSWORD_HASH={hashed}")


if __name__ == "__main__":
    main()
