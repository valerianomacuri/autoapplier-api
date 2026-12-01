from cryptography.fernet import Fernet


class FernetCipher:
    """Cifrado simétrico. La clave se valida al primer uso para no impedir el arranque en dev."""

    def __init__(self, key: str):
        self._key = key
        self._fernet: Fernet | None = None

    def _get(self) -> Fernet:
        if self._fernet is None:
            if not self._key:
                raise RuntimeError("FERNET_KEY no está configurada")
            self._fernet = Fernet(self._key.encode())
        return self._fernet

    def encrypt(self, plaintext: str) -> str:
        return self._get().encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        return self._get().decrypt(ciphertext.encode()).decode()
