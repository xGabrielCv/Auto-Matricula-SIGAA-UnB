"""O que entra e o que fica de fora do executável — usado pelos dois .spec."""
from __future__ import annotations

import os
import sys

# Partes de bibliotecas que o programa nunca usa (realce de código, markdown, testes, documentação,
# compressores e servidores antigos). Sem elas o .exe fica menor e abre mais rápido.
EXCLUIR = [
    "pygments", "markdown_it", "mdurl", "rich.markdown", "rich.syntax", "rich.traceback",
    "unittest", "doctest", "pydoc", "pydoc_data", "pdb", "xmlrpc", "ftplib", "turtle", "turtledemo", "idlelib",
    "multiprocessing", "concurrent.futures.process", "_pydecimal", "_pydatetime", "tarfile", "lzma", "_lzma",
    "bz2", "_bz2", "_zstd", "compression.zstd", "lxml", "html5lib", "chardet", "cchardet", "charset_normalizer",
    "pytest", "trio", "h2", "socksio", "brotli", "brotlicffi", "zstandard", "click", "setuptools", "pip",
]


def arquivos_de_dados(raiz: str) -> list:
    """Interface Web e ajuda offline vão DENTRO do .exe. Dos docs, só os do usuário."""
    return [
        (os.path.join(raiz, "app/web/static"), "app/web/static"),
        (os.path.join(raiz, "docs/GUIA_DE_USO.md"), "docs"),
        (os.path.join(raiz, "docs/SEGURANCA.md"), "docs"),
    ]


def preparar(pasta_spec: str) -> str:
    """Raiz do projeto, com a pasta dos .spec fora do caminho de importação do programa."""
    if pasta_spec in sys.path:
        sys.path.remove(pasta_spec)
    return os.path.abspath(os.path.join(pasta_spec, ".."))
