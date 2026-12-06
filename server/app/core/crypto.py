import base64
import binascii

from cryptography.fernet import Fernet, MultiFernet


class MasterKeyError(ValueError):
    pass


def master_keyring(setting: str | None) -> MultiFernet:
    if not setting:
        raise MasterKeyError("INKSTAGE_MASTER_KEYS is required")
    keys = []
    for value in setting.split(","):
        try:
            encoded = value.strip().encode("ascii")
            decoded = base64.b64decode(encoded, altchars=b"-_", validate=True)
            if len(decoded) != 32 or base64.urlsafe_b64encode(decoded) != encoded:
                raise ValueError
            keys.append(Fernet(encoded))
        except (ValueError, binascii.Error):
            raise MasterKeyError(
                "INKSTAGE_MASTER_KEYS must contain comma-separated Fernet keys"
            ) from None
    return MultiFernet(keys)


def generate_master_key() -> str:
    return Fernet.generate_key().decode("ascii")
