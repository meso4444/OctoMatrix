"""Noise_XXpsk3_25519_ChaChaPoly_SHA256(Noise Protocol Framework revision 34)。

Octo App 端到端加密的 VM 端。只用持續維護的原語:`cryptography` 的 X25519 與 ChaCha20-Poly1305,
標準庫的 hashlib/hmac;握手狀態機依規格寫,與 App 端(octofriends-app 的 app/noise/noise_src.mjs)
同一份邏輯,以官方測試向量與雙方交叉測試驗證。

    initiator(App): -> e   <- e, ee, s, es   -> s, se, psk
    responder(VM) : 反向

用法:
    hs = Handshake(initiator=False, s_priv=<32 位元組>, psk=<32 位元組>, prologue=b'...')
    payload = hs.read_message(msg1); msg2 = hs.write_message(b''); hs.read_message(msg3)
    hs.done -> hs.send / hs.recv 是 CipherState,用 encrypt(plaintext)/decrypt(ciphertext)
    hs.remote_static 是對方的靜態公鑰(第三則訊息後才有)
"""
import hashlib
import hmac
import os

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

PROTOCOL_NAME = b'Noise_XXpsk3_25519_ChaChaPoly_SHA256'
MAX_MESSAGE = 65535        # Noise 訊息上限(含 16 位元組認證標籤)
TAG_LEN = 16
HASHLEN = 32
DHLEN = 32
# 每則握手訊息要處理的 token;psk3 把 psk 接在第三則最後
MESSAGES = (('e',), ('e', 'ee', 's', 'es'), ('s', 'se', 'psk'))

_ZERO = b''


class NoiseError(Exception):
    pass


def _hkdf(ck: bytes, ikm: bytes, n: int):
    tk = hmac.new(ck, ikm, hashlib.sha256).digest()
    o1 = hmac.new(tk, b'\x01', hashlib.sha256).digest()
    o2 = hmac.new(tk, o1 + b'\x02', hashlib.sha256).digest()
    if n == 2:
        return o1, o2
    return o1, o2, hmac.new(tk, o2 + b'\x03', hashlib.sha256).digest()


def _nonce(n: int) -> bytes:
    return b'\x00' * 4 + n.to_bytes(8, 'little')


class CipherState:
    def __init__(self, k: bytes = None):
        self.k = k
        self.n = 0

    def has_key(self) -> bool:
        return self.k is not None

    def encrypt_with_ad(self, ad: bytes, pt: bytes) -> bytes:
        if self.k is None:
            return pt
        if self.n >= 0xffffffffffffffff:
            raise NoiseError('nonce exhausted')
        ct = ChaCha20Poly1305(self.k).encrypt(_nonce(self.n), pt, ad)
        self.n += 1
        return ct

    def decrypt_with_ad(self, ad: bytes, ct: bytes) -> bytes:
        if self.k is None:
            return ct
        if self.n >= 0xffffffffffffffff:
            raise NoiseError('nonce exhausted')
        try:
            pt = ChaCha20Poly1305(self.k).decrypt(_nonce(self.n), ct, ad)
        except Exception as e:                  # InvalidTag:認證失敗,n 不前進
            raise NoiseError('decrypt failed') from e
        self.n += 1
        return pt

    def encrypt(self, pt: bytes) -> bytes:      # 傳輸階段
        return self.encrypt_with_ad(b'', pt)

    def decrypt(self, ct: bytes) -> bytes:
        return self.decrypt_with_ad(b'', ct)


class _Symmetric:
    def __init__(self, name: bytes):
        self.h = name.ljust(HASHLEN, b'\x00') if len(name) <= HASHLEN else hashlib.sha256(name).digest()
        self.ck = self.h
        self.cs = CipherState()

    def mix_key(self, ikm: bytes):
        self.ck, k = _hkdf(self.ck, ikm, 2)
        self.cs = CipherState(k)

    def mix_hash(self, data: bytes):
        self.h = hashlib.sha256(self.h + data).digest()

    def mix_key_and_hash(self, ikm: bytes):
        self.ck, th, k = _hkdf(self.ck, ikm, 3)
        self.mix_hash(th)
        self.cs = CipherState(k)

    def encrypt_and_hash(self, pt: bytes) -> bytes:
        ct = self.cs.encrypt_with_ad(self.h, pt)
        self.mix_hash(ct)
        return ct

    def decrypt_and_hash(self, ct: bytes) -> bytes:
        pt = self.cs.decrypt_with_ad(self.h, ct)
        self.mix_hash(ct)
        return pt

    def split(self):
        k1, k2 = _hkdf(self.ck, _ZERO, 2)
        return CipherState(k1), CipherState(k2)


def generate_private() -> bytes:
    return os.urandom(32)


def public_from_private(priv: bytes) -> bytes:
    return X25519PrivateKey.from_private_bytes(priv).public_key().public_bytes_raw()


def _dh(priv: bytes, pub: bytes) -> bytes:
    try:
        return X25519PrivateKey.from_private_bytes(priv).exchange(X25519PublicKey.from_public_bytes(pub))
    except ValueError as e:                     # 低階公鑰(結果全零)等
        raise NoiseError('bad dh') from e


class Handshake:
    def __init__(self, initiator: bool, s_priv: bytes, psk: bytes, prologue: bytes = b'', e_priv: bytes = None):
        if len(s_priv) != 32 or len(psk) != 32:
            raise NoiseError('static key and psk must be 32 bytes')
        self.initiator = bool(initiator)
        self.s_priv = s_priv
        self.s_pub = public_from_private(s_priv)
        self.psk = psk
        self._fixed_e = e_priv                  # 只給測試向量用;正式一律安全亂數
        self.e_priv = self.e_pub = None
        self.re = None
        self.remote_static = None
        self.msg_index = 0
        self.sym = _Symmetric(PROTOCOL_NAME)
        self.sym.mix_hash(prologue)
        self.done = False
        self.send = self.recv = None

    @property
    def handshake_hash(self) -> bytes:
        return self.sym.h

    def _my_turn(self) -> bool:
        return (self.msg_index % 2 == 0) == self.initiator

    def write_message(self, payload: bytes = b'') -> bytes:
        if self.done or not self._my_turn():
            raise NoiseError('not my turn')
        parts = []
        for t in MESSAGES[self.msg_index]:
            if t == 'e':
                self.e_priv = self._fixed_e or generate_private()
                self._fixed_e = None
                self.e_pub = public_from_private(self.e_priv)
                parts.append(self.e_pub)
                self.sym.mix_hash(self.e_pub)
                self.sym.mix_key(self.e_pub)
            elif t == 's':
                parts.append(self.sym.encrypt_and_hash(self.s_pub))
            else:
                self._dh_or_psk(t)
        parts.append(self.sym.encrypt_and_hash(payload))
        out = b''.join(parts)
        if len(out) > MAX_MESSAGE:
            raise NoiseError('message too long')
        self._advance()
        return out

    def read_message(self, msg: bytes) -> bytes:
        if self.done or self._my_turn():
            raise NoiseError('not my turn')
        if len(msg) > MAX_MESSAGE:
            raise NoiseError('message too long')
        pos = 0

        def take(n):
            nonlocal pos
            if pos + n > len(msg):
                raise NoiseError('short message')
            r = msg[pos:pos + n]
            pos += n
            return r

        for t in MESSAGES[self.msg_index]:
            if t == 'e':
                self.re = take(DHLEN)
                self.sym.mix_hash(self.re)
                self.sym.mix_key(self.re)
            elif t == 's':
                self.remote_static = self.sym.decrypt_and_hash(take(DHLEN + TAG_LEN if self.sym.cs.has_key() else DHLEN))
            else:
                self._dh_or_psk(t)
        payload = self.sym.decrypt_and_hash(msg[pos:])
        self._advance()
        return payload

    def _dh_or_psk(self, t: str):
        ini = self.initiator
        if t == 'ee':
            self.sym.mix_key(_dh(self.e_priv, self.re))
        elif t == 'es':
            self.sym.mix_key(_dh(self.e_priv, self.remote_static) if ini else _dh(self.s_priv, self.re))
        elif t == 'se':
            self.sym.mix_key(_dh(self.s_priv, self.re) if ini else _dh(self.e_priv, self.remote_static))
        elif t == 'psk':
            self.sym.mix_key_and_hash(self.psk)

    def _advance(self):
        self.msg_index += 1
        if self.msg_index == len(MESSAGES):
            c1, c2 = self.sym.split()
            self.send, self.recv = (c1, c2) if self.initiator else (c2, c1)
            self.done = True
