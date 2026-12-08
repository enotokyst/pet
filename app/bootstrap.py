"""Idempotent configured administrator provisioning; never reset existing accounts."""
import os

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .models import User


async def ensure_admin_accounts(db):
    accounts = [(os.getenv('ADMIN_EMAIL', 'admin@example.com').strip().lower(),
                 os.getenv('ADMIN_PASSWORD', 'admin123'), 'ADMIN')]
    email = os.getenv('SUPERADMIN_EMAIL', '').strip().lower()
    password = os.getenv('SUPERADMIN_PASSWORD', '')
    if email or password:
        if not email or '@' not in email or len(password) < 12:
            raise RuntimeError('Set SUPERADMIN_EMAIL and SUPERADMIN_PASSWORD (at least 12 characters).')
        if email == accounts[0][0]:
            raise RuntimeError('The main administrator must have a separate email address.')
        accounts.append((email, password, 'SUPERADMIN'))
    for email, password, role in accounts:
        existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if existing:
            if role == 'SUPERADMIN' and not existing.is_superadmin():
                raise RuntimeError('SUPERADMIN_EMAIL belongs to another account; choose a separate address.')
            continue
        user = User(email=email, role=role, status='CONFIRMED', is_active=True)
        user.set_password(password)
        db.add(user)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if not existing or (role == 'SUPERADMIN' and not existing.is_superadmin()):
                raise
