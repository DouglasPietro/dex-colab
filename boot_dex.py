#!/usr/bin/env python3
"""Sobe o DEX no Colab pelo Terminal (nao depende da celula nem do kernel).

Uso no Terminal do Colab:
    curl -sL https://raw.githubusercontent.com/DouglasPietro/dex-colab/main/boot_dex.py -o /content/boot.py
    python3 /content/boot.py <senha>

Baixa o DEX.zip do GitHub, grava o .env decifrando env.enc com a senha,
instala as dependencias e inicia o dex_colab_server.py (que publica o link
no site https://dex-pietr.netlify.app/api/hub). Nada de segredo fica no
repositorio: env.enc e so o texto cifrado.
"""
from __future__ import annotations

import base64
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://raw.githubusercontent.com/DouglasPietro/dex-colab/main/"
DEST = Path("/content/DEX")
TMP = Path("/content/_dex_extract")


def xor_stream(dados: bytes, senha: str) -> bytes:
    chave = hashlib.sha256(senha.encode("utf-8")).digest()
    out = bytearray()
    i = 0
    while len(out) < len(dados):
        h = hashlib.sha256(chave + i.to_bytes(4, "big")).digest()
        bloco = dados[len(out):len(out) + 32]
        out.extend(bytes(a ^ b for a, b in zip(bloco, h)))
        i += 1
    return bytes(out)


def baixar(nome: str, destino: Path) -> None:
    if destino.exists():
        destino.unlink()
    urllib.request.urlretrieve(BASE + nome, destino)


def main() -> int:
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print("uso: python3 boot_dex.py <senha>", flush=True)
        return 2
    senha = sys.argv[1].strip()

    print("--- baixando DEX.zip ---", flush=True)
    shutil.rmtree(TMP, ignore_errors=True)
    TMP.mkdir(parents=True, exist_ok=True)
    baixar("DEX.zip", TMP / "DEX.zip")
    with zipfile.ZipFile(TMP / "DEX.zip") as z:
        z.extractall(TMP)
    shutil.rmtree(DEST, ignore_errors=True)
    dirs = [p for p in TMP.iterdir() if p.is_dir()]
    src = dirs[0] if (len(dirs) == 1 and (dirs[0] / "main.py").exists()) else TMP
    shutil.move(str(src), str(DEST))

    # servidor sempre na versao mais nova (publicado no site)
    try:
        urllib.request.urlretrieve("https://dex-pietr.netlify.app/dex_colab_server.py", DEST / "dex_colab_server.py")
        print("dex_colab_server.py atualizado pelo site", flush=True)
    except Exception as e:  # noqa: BLE001
        print("Sem atualizacao do servidor (usando o do zip):", e, flush=True)

    # .env cifrado (env.enc) + senha
    baixar("env.enc", TMP / "env.enc")
    cifra = base64.b64decode((TMP / "env.enc").read_bytes())
    env = xor_stream(cifra, senha)
    if b"=" not in env or len(env) < 200:
        print("ERRO: .env decifrado invalido (senha errada?)", flush=True)
        return 3
    (DEST / ".env").write_bytes(env)
    print("Usando .env do env.enc (%d bytes)" % len(env), flush=True)

    print("--- instalando dependencias ---", flush=True)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "-r", str(DEST / "requirements-colab.txt")])

    print("--- iniciando DEX hub + gateway + tunel ---", flush=True)
    os.chdir(DEST)
    os.execv(sys.executable, [sys.executable, "-u", "dex_colab_server.py"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
