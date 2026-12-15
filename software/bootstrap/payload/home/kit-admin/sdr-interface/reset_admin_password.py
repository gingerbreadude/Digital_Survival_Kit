"""Local terminal password reset. Never accepts passwords as arguments or files."""
import getpass
import os
import sys
from pathlib import Path
from admin_store import AdminStore

if __name__=='__main__':
    if os.environ.get('SSH_CONNECTION') or not sys.stdin.isatty():
        raise SystemExit('Run this from an interactive terminal directly on the kit.')
    password=getpass.getpass('New admin password (12–256 characters): ')
    confirmation=getpass.getpass('Confirm new admin password: ')
    if password!=confirmation:
        raise SystemExit('Passwords did not match. Nothing changed.')
    try:
        AdminStore(Path(__file__).resolve().parent/'data').reset_password(password)
    except (ValueError,PermissionError) as error:
        raise SystemExit(str(error))
    print('Admin password reset. Previous admin sessions are invalid; lock state preserved.')
