"""Small data-only adapters for interoperating with existing rule formats.

Only explicit rule parameters reach a standard provider. No dynamic provider,
class name, generated keys, fallback keys, or external library downloads.
"""

import base64
import hmac
import json
import re
import sys

from rule_context import Unsupported


def _bytes(value, encoded=False):
    if isinstance(value, dict) and value.keys() == {"base64"}:
        value, encoded = value["base64"], True
    if not isinstance(value, str) or len(value) > 1_500_000:
        raise ValueError
    if encoded:
        text = "".join(value.split())
        return base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
    return value.encode("utf-8")


def _cipher(name, mode, key, iv, data, encrypt):
    block = 16 if name == "AES" else 8
    if len(key) not in ((16, 24, 32) if name == "AES" else (8,)):
        raise ValueError
    if len(iv) != (block if mode == "CBC" else 0):
        raise ValueError
    if hasattr(sys, "getandroidapilevel") or sys.platform == "android":
        from java import jclass

        provider = jclass("javax.crypto.Cipher")
        cipher = provider.getInstance(f"{name}/{mode}/NoPadding")
        spec = jclass("javax.crypto.spec.SecretKeySpec")(key, name)
        direction = provider.ENCRYPT_MODE if encrypt else provider.DECRYPT_MODE
        if iv:
            cipher.init(
                direction, spec, jclass("javax.crypto.spec.IvParameterSpec")(iv)
            )
        else:
            cipher.init(direction, spec)
        return bytes(cipher.doFinal(data))
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    if name == "DES":
        # Compatibility only with legacy DES-encoded fields.
        from cryptography.hazmat.decrepit.ciphers.algorithms import TripleDES

        algorithm = TripleDES(key * 3)
    else:
        algorithm = algorithms.AES(key)
    cipher = Cipher(algorithm, modes.CBC(iv) if iv else modes.ECB())
    op = cipher.encryptor() if encrypt else cipher.decryptor()
    return op.update(data) + op.finalize()


def transform(payload):
    try:
        if not isinstance(payload, str) or len(payload) > 1_600_000:
            raise ValueError
        action, value, secret, spec, vector = json.loads(payload)
        if action in ("hmac", "hmac64"):
            digest = spec.lower().replace("-", "").removeprefix("hmac")
            if digest not in ("sha1", "sha256", "sha384", "sha512", "md5"):
                raise ValueError
            mac = hmac.digest(_bytes(secret), _bytes(value), digest)
            return mac.hex() if action == "hmac" else base64.b64encode(mac).decode()
        if action not in ("encode", "hex", "decode"):
            raise ValueError
        match = re.fullmatch(
            r"(AES|DES)/(CBC|ECB)/(PKCS[57]PADDING|ZEROPADDING|NOPADDING)", spec.upper()
        )
        if not match:
            raise Unsupported("未支持该数据编码格式")
        name, mode, padding = match.groups()
        encrypt = action != "decode"
        data = _bytes(value, not encrypt)
        key, iv = _bytes(secret), _bytes(vector or "")
        block = 16 if name == "AES" else 8
        if encrypt:
            if padding.startswith("PKCS"):
                n = block - len(data) % block
                data += bytes([n]) * n
            elif padding == "ZEROPADDING":
                data += bytes(-len(data) % block)
        if not data or len(data) % block:
            raise ValueError
        out = _cipher(name, mode, key, iv, data, encrypt)
        if encrypt:
            return out.hex() if action == "hex" else base64.b64encode(out).decode()
        if padding.startswith("PKCS"):
            n = out[-1]
            if not 1 <= n <= block or out[-n:] != bytes([n]) * n:
                raise ValueError
            out = out[:-n]
        elif padding == "ZEROPADDING":
            out = out.rstrip(b"\0")
        return out.decode("utf-8")
    except Unsupported:
        raise
    except Exception:
        # Never include raw parameters or provider exceptions in diagnostics.
        raise Unsupported("规则数据转换失败，请检查输入格式与字符编码") from None
