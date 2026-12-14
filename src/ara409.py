#!/usr/bin/env python3
"""ARA 409 — Ambiente: o doctor do ambiente de desenvolvimento.

Examina uma pasta de projeto localmente: ferramentas esperadas e suas
versões, portas ocupadas, variáveis de ambiente (só presença/ausência,
nunca valores), arquivos de setup e reprodutibilidade (manifestos e
lockfiles). Python 3.12, somente biblioteca padrão, sem rede externa:
o servidor escuta apenas em 127.0.0.1:4090 e a checagem de portas é um
connect local.

A demo é determinística: usa um retrato embutido de um projeto de
exemplo e passa pelo mesmo avaliador da checagem real, sem depender
das versões instaladas na máquina.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from xml.sax.saxutils import escape as xml_escape

VERSAO = "1.0.0"
PORTA_PADRAO = 4090
HOST = "127.0.0.1"
SLOGAN = "O ambiente, em exame."

# ---------------------------------------------------------------- versões

_RE_VERSAO = re.compile(r"(\d+(?:\.\d+){0,3})")


def parse_versao(texto):
    """Extrai a primeira versão numérica de um texto -> tupla de ints."""
    if texto is None:
        return None
    m = _RE_VERSAO.search(str(texto))
    if not m:
        return None
    return tuple(int(p) for p in m.group(1).split("."))


def fmt_versao(tupla):
    if not tupla:
        return "—"
    return ".".join(str(p) for p in tupla)


def versao_atende(instalada, minima):
    """True se instalada >= minima (tuplas comparadas com preenchimento)."""
    if instalada is None:
        return False
    if minima is None:
        return True
    n = max(len(instalada), len(minima))
    a = instalada + (0,) * (n - len(instalada))
    b = minima + (0,) * (n - len(minima))
    return a >= b


def versao_minima_de_intervalo(texto):
    """Extrai o piso de um intervalo tipo '>=20', '^18.2', '3.11.x', '>=3.11,<4'."""
    if not texto:
        return None
    texto = str(texto).strip()
    # Piso explícito com >= ou > ou == ou ~=
    m = re.search(r"(?:>=|==|~=)\s*v?(\d+(?:\.\d+){0,3})", texto)
    if m:
        return parse_versao(m.group(1))
    m = re.search(r">\s*v?(\d+(?:\.\d+){0,3})", texto)
    if m:
        return parse_versao(m.group(1))
    # ^20.1 / ~20.1 / 20.x / 20 / v20.1.0
    m = re.search(r"[\^~]?\s*v?(\d+(?:\.\d+){0,3})", texto)
    if m:
        return parse_versao(m.group(1))
    return None


# ------------------------------------------------------------- ferramentas

# nome canônico -> (comandos candidatos, argumentos de versão)
FERRAMENTAS_CONHECIDAS = {
    "python3": (["python3", "python"], ["--version"]),
    "node": (["node"], ["--version"]),
    "npm": (["npm"], ["--version"]),
    "go": (["go"], ["version"]),
    "java": (["java"], ["-version"]),
    "rustc": (["rustc"], ["--version"]),
    "cargo": (["cargo"], ["--version"]),
    "ruby": (["ruby"], ["--version"]),
    "php": (["php"], ["--version"]),
    "git": (["git"], ["--version"]),
    "make": (["make"], ["--version"]),
    "docker": (["docker"], ["--version"]),
}

ALIASES = {
    "python": "python3",
    "python3": "python3",
    "nodejs": "node",
    "node": "node",
    "golang": "go",
    "go": "go",
    "openjdk": "java",
    "jdk": "java",
    "java": "java",
    "rust": "rustc",
    "rustc": "rustc",
}


def nome_canonico(nome):
    chave = str(nome).strip().lower()
    return ALIASES.get(chave, chave)


def versao_instalada_real(nome, comando=None):
    """Roda `<comando> --version` localmente e devolve a tupla ou None."""
    canonico = nome_canonico(nome)
    candidatos, args = FERRAMENTAS_CONHECIDAS.get(
        canonico, ([comando or canonico], ["--version"])
    )
    if comando:
        candidatos = [comando] + [c for c in candidatos if c != comando]
    for cand in candidatos:
        caminho = shutil.which(cand)
        if not caminho:
            continue
        try:
            proc = subprocess.run(
                [caminho] + args,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        saida = (proc.stdout or "") + "\n" + (proc.stderr or "")
        versao = parse_versao(saida)
        if versao is None:
            continue
        # Java antigo: "1.8.0" significa Java 8.
        if canonico == "java" and len(versao) >= 2 and versao[0] == 1:
            versao = versao[1:]
        return versao
    return None


def porta_ocupada_real(porta, timeout=0.3):
    """True se algo aceita conexão TCP em 127.0.0.1:porta (só local)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((HOST, int(porta))) == 0


# ------------------------------------------------------------ leitura local

LIMITE_LEITURA = 1_000_000


def _ler_texto(caminho):
    try:
        with open(caminho, "rb") as fh:
            dados = fh.read(LIMITE_LEITURA)
        return dados.decode("utf-8", errors="replace")
    except OSError:
        return None


def chaves_env_example(texto):
    """Nomes das variáveis de um .env.example — só os nomes, nunca valores."""
    chaves = []
    for linha in (texto or "").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        if linha.startswith("export "):
            linha = linha[len("export "):].lstrip()
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=", linha)
        if m and m.group(1) not in chaves:
            chaves.append(m.group(1))
    return chaves


def carregar_config(pasta):
    """Lê .ara409.json (requisitos declarados). Erros viram ValueError."""
    caminho = Path(pasta) / ".ara409.json"
    if not caminho.is_file():
        return {}
    texto = _ler_texto(caminho)
    try:
        dados = json.loads(texto or "")
    except json.JSONDecodeError as exc:
        raise ValueError(f".ara409.json inválido: {exc.msg}") from exc
    if not isinstance(dados, dict):
        raise ValueError(".ara409.json deve ser um objeto JSON")
    ferramentas = dados.get("ferramentas", [])
    if not isinstance(ferramentas, list):
        raise ValueError('"ferramentas" deve ser uma lista')
    for item in ferramentas:
        if not isinstance(item, dict) or not item.get("nome"):
            raise ValueError('cada ferramenta precisa de "nome"')
    portas = dados.get("portas", [])
    if not isinstance(portas, list):
        raise ValueError('"portas" deve ser uma lista')
    for porta in portas:
        if isinstance(porta, bool) or not isinstance(porta, int) or not 1 <= porta <= 65535:
            raise ValueError(f"porta inválida em .ara409.json: {porta!r}")
    for campo in ("variaveis", "arquivos"):
        valor = dados.get(campo, [])
        if not isinstance(valor, list) or not all(isinstance(v, str) for v in valor):
            raise ValueError(f'"{campo}" deve ser uma lista de textos')
    return dados


def inferir_ferramentas(pasta, arquivos):
    """Infere ferramentas e versões mínimas dos manifestos presentes."""
    pasta = Path(pasta)
    achadas = {}

    def registrar(nome, minima=None):
        canonico = nome_canonico(nome)
        atual = achadas.get(canonico)
        if atual is None:
            achadas[canonico] = {"nome": canonico, "minimo": minima}
        elif minima is not None and (
            atual["minimo"] is None or versao_atende(minima, atual["minimo"])
        ):
            atual["minimo"] = minima

    if "package.json" in arquivos:
        registrar("node")
        texto = _ler_texto(pasta / "package.json")
        try:
            pacote = json.loads(texto or "{}")
        except json.JSONDecodeError:
            pacote = {}
        engines = pacote.get("engines") or {}
        if isinstance(engines, dict):
            if engines.get("node"):
                registrar("node", versao_minima_de_intervalo(engines["node"]))
            if engines.get("npm"):
                registrar("npm", versao_minima_de_intervalo(engines["npm"]))
    if ".nvmrc" in arquivos:
        registrar("node", parse_versao(_ler_texto(pasta / ".nvmrc") or ""))
    if "pyproject.toml" in arquivos:
        registrar("python3")
        texto = _ler_texto(pasta / "pyproject.toml") or ""
        m = re.search(r'requires-python\s*=\s*"([^"]+)"', texto)
        if m:
            registrar("python3", versao_minima_de_intervalo(m.group(1)))
    if any(a in arquivos for a in ("requirements.txt", "setup.py", "Pipfile")):
        registrar("python3")
    if ".python-version" in arquivos:
        registrar("python3", parse_versao(_ler_texto(pasta / ".python-version") or ""))
    if "go.mod" in arquivos:
        texto = _ler_texto(pasta / "go.mod") or ""
        m = re.search(r"^go\s+(\d+(?:\.\d+){0,2})", texto, re.MULTILINE)
        registrar("go", parse_versao(m.group(1)) if m else None)
    if "pom.xml" in arquivos:
        texto = _ler_texto(pasta / "pom.xml") or ""
        m = re.search(r"<java\.version>\s*([\d.]+)\s*</java\.version>", texto)
        if not m:
            m = re.search(
                r"<maven\.compiler\.(?:source|release)>\s*([\d.]+)\s*<", texto
            )
        minima = parse_versao(m.group(1)) if m else None
        if minima and len(minima) >= 2 and minima[0] == 1:
            minima = minima[1:]
        registrar("java", minima)
    for gradle in ("build.gradle", "build.gradle.kts"):
        if gradle in arquivos:
            texto = _ler_texto(pasta / gradle) or ""
            m = re.search(r"VERSION_(\d+)", texto)
            if not m:
                m = re.search(r"sourceCompatibility\s*=?\s*['\"]([\d.]+)['\"]", texto)
            registrar("java", parse_versao(m.group(1)) if m else None)
    if "Cargo.toml" in arquivos:
        texto = _ler_texto(pasta / "Cargo.toml") or ""
        m = re.search(r'rust-version\s*=\s*"([\d.]+)"', texto)
        registrar("rustc", parse_versao(m.group(1)) if m else None)
    if "Gemfile" in arquivos:
        texto = _ler_texto(pasta / "Gemfile") or ""
        m = re.search(r"""^\s*ruby\s+['"]([^'"]+)['"]""", texto, re.MULTILINE)
        registrar("ruby", versao_minima_de_intervalo(m.group(1)) if m else None)
    if "composer.json" in arquivos:
        texto = _ler_texto(pasta / "composer.json") or ""
        try:
            dados = json.loads(texto or "{}")
        except json.JSONDecodeError:
            dados = {}
        php = (dados.get("require") or {}).get("php")
        registrar("php", versao_minima_de_intervalo(php) if php else None)
    if ".tool-versions" in arquivos:
        for linha in (_ler_texto(pasta / ".tool-versions") or "").splitlines():
            partes = linha.split()
            if len(partes) >= 2:
                registrar(partes[0], parse_versao(partes[1]))
    return achadas


LOCKFILES = [
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "bun.lockb",
    "poetry.lock",
    "uv.lock",
    "Pipfile.lock",
    "go.sum",
    "Cargo.lock",
    "Gemfile.lock",
    "composer.lock",
]

# (manifestos, lockfiles aceitos, rótulo, lock é esperado?)
PARES_REPRODUTIBILIDADE = [
    (["package.json"], ["package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb"], "Node", True),
    (["pyproject.toml"], ["poetry.lock", "uv.lock"], "Python (pyproject)", True),
    (["Pipfile"], ["Pipfile.lock"], "Python (Pipfile)", True),
    (["go.mod"], ["go.sum"], "Go", True),
    (["Cargo.toml"], ["Cargo.lock"], "Rust", True),
    (["Gemfile"], ["Gemfile.lock"], "Ruby", True),
    (["composer.json"], ["composer.lock"], "PHP", True),
    (["pom.xml"], [], "Java (Maven)", False),
    (["build.gradle", "build.gradle.kts"], ["gradle.lockfile"], "Java (Gradle)", False),
]


def _portas_do_compose(pasta, arquivos):
    portas = []
    for nome in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
        if nome not in arquivos:
            continue
        texto = _ler_texto(Path(pasta) / nome) or ""
        for m in re.finditer(r"""["']?(\d{2,5}):\d{2,5}["']?""", texto):
            porta = int(m.group(1))
            if 1 <= porta <= 65535 and porta not in portas:
                portas.append(porta)
    return portas


def coletar(pasta, ambiente=None, versao_fn=None, porta_fn=None):
    """Coleta o retrato real de uma pasta (sem guardar valor de variável)."""
    pasta = Path(pasta)
    if not pasta.is_dir():
        raise ValueError(f"pasta não encontrada: {pasta}")
    ambiente = os.environ if ambiente is None else ambiente
    versao_fn = versao_instalada_real if versao_fn is None else versao_fn
    porta_fn = porta_ocupada_real if porta_fn is None else porta_fn

    arquivos = sorted(p.name for p in pasta.iterdir() if p.is_file())
    conjunto = set(arquivos)
    config = carregar_config(pasta)

    ferramentas = inferir_ferramentas(pasta, conjunto)
    for item in config.get("ferramentas", []):
        canonico = nome_canonico(item["nome"])
        minima = parse_versao(item.get("minimo")) if item.get("minimo") else None
        atual = ferramentas.get(canonico)
        if atual is None:
            ferramentas[canonico] = {
                "nome": canonico,
                "minimo": minima,
                "comando": item.get("comando"),
            }
        else:
            if minima is not None:
                atual["minimo"] = minima
            if item.get("comando"):
                atual["comando"] = item["comando"]
    lista_ferramentas = []
    for nome in sorted(ferramentas):
        spec = ferramentas[nome]
        instalada = versao_fn(nome, spec.get("comando"))
        lista_ferramentas.append(
            {
                "nome": nome,
                "minimo": fmt_versao(spec["minimo"]) if spec["minimo"] else None,
                "instalada": fmt_versao(instalada) if instalada else None,
            }
        )

    portas = []
    for porta in list(config.get("portas", [])) + _portas_do_compose(pasta, conjunto):
        if porta not in portas:
            portas.append(porta)
    lista_portas = [
        {"porta": porta, "ocupada": bool(porta_fn(porta))} for porta in sorted(portas)
    ]

    nomes_vars = []
    if ".env.example" in conjunto:
        nomes_vars.extend(chaves_env_example(_ler_texto(pasta / ".env.example")))
    for nome in config.get("variaveis", []):
        if nome not in nomes_vars:
            nomes_vars.append(nome)
    lista_vars = []
    for nome in nomes_vars:
        if nome not in ambiente:
            estado = "ausente"
        elif ambiente[nome] == "":
            estado = "vazia"
        else:
            estado = "presente"
        lista_vars.append({"nome": nome, "estado": estado})

    tem_readme = any(a.lower().startswith("readme") for a in arquivos)
    tem_makefile = any(a in conjunto for a in ("Makefile", "makefile", "GNUmakefile", "justfile"))
    locks_presentes = [l for l in LOCKFILES if l in conjunto]
    lista_arquivos = [
        {"nome": "README", "presente": tem_readme},
        {"nome": "Makefile", "presente": tem_makefile},
        {"nome": ".gitignore", "presente": ".gitignore" in conjunto},
        {"nome": "LICENSE", "presente": any(a.upper().startswith(("LICENSE", "LICENCE")) for a in arquivos)},
        {"nome": "lockfile", "presente": bool(locks_presentes),
         "detalhe": ", ".join(locks_presentes) if locks_presentes else None},
    ]
    if ".env.example" in conjunto or config.get("variaveis"):
        lista_arquivos.append(
            {"nome": ".env.example", "presente": ".env.example" in conjunto}
        )
    for nome in config.get("arquivos", []):
        ja = [a["nome"] for a in lista_arquivos]
        # README.md/LICENÇA declarados não duplicam o exame genérico.
        if nome.lower().startswith("readme") and "README" in ja:
            continue
        if nome.upper().startswith(("LICENSE", "LICENCE")) and "LICENSE" in ja:
            continue
        if nome not in ja:
            lista_arquivos.append(
                {"nome": nome, "presente": (pasta / nome).exists()}
            )

    repro = []
    for manifestos, locks, rotulo, lock_esperado in PARES_REPRODUTIBILIDADE:
        manifesto = next((m for m in manifestos if m in conjunto), None)
        lock = next((l for l in locks if l in conjunto), None)
        if manifesto and lock:
            repro.append({"item": rotulo, "situacao": "completo",
                          "detalhe": f"{manifesto} + {lock}"})
        elif manifesto and lock_esperado:
            repro.append({"item": rotulo, "situacao": "sem-lock",
                          "detalhe": f"{manifesto} sem {'/'.join(locks)}"})
        elif manifesto:
            repro.append({"item": rotulo, "situacao": "sem-lock-padrao",
                          "detalhe": f"{manifesto} (ecossistema sem lockfile padrão)"})
        elif lock:
            repro.append({"item": rotulo, "situacao": "lock-sem-manifesto",
                          "detalhe": f"{lock} sem {'/'.join(manifestos)}"})
    if "requirements.txt" in conjunto:
        linhas = []
        for linha in (_ler_texto(pasta / "requirements.txt") or "").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith(("#", "-")):
                linhas.append(linha)
        sem_pin = [l for l in linhas if "==" not in l]
        if linhas and not sem_pin:
            repro.append({"item": "requirements.txt", "situacao": "completo",
                          "detalhe": f"{len(linhas)} dependências fixadas com =="})
        elif linhas:
            repro.append({"item": "requirements.txt", "situacao": "sem-pin",
                          "detalhe": f"{len(sem_pin)} de {len(linhas)} dependências sem =="})
    if "package.json" in conjunto:
        try:
            pacote = json.loads(_ler_texto(pasta / "package.json") or "{}")
        except json.JSONDecodeError:
            pacote = {}
        frouxas = 0
        for secao in ("dependencies", "devDependencies"):
            deps = pacote.get(secao) or {}
            if isinstance(deps, dict):
                frouxas += sum(
                    1 for v in deps.values() if str(v).strip() in ("*", "latest", "")
                )
        if frouxas:
            repro.append({"item": "package.json (versões)", "situacao": "sem-pin",
                          "detalhe": f"{frouxas} dependência(s) em * ou latest"})
    if not repro:
        repro.append({"item": "manifestos", "situacao": "nenhum",
                      "detalhe": "nenhum manifesto conhecido na pasta"})

    return {
        "projeto": pasta.resolve().name or str(pasta),
        "origem": "pasta local",
        "pasta": str(pasta),
        "ferramentas": lista_ferramentas,
        "portas": lista_portas,
        "variaveis": lista_vars,
        "arquivos": lista_arquivos,
        "reprodutibilidade": repro,
    }


# ------------------------------------------------------------------ exame

ROTULOS_CATEGORIA = {
    "ferramentas": "Ferramentas",
    "portas": "Portas",
    "variaveis": "Variáveis de ambiente",
    "arquivos": "Arquivos de setup",
    "reprodutibilidade": "Reprodutibilidade",
}


def _exame(categoria, item, status, esperado, observado, recomendacao=None):
    return {
        "categoria": categoria,
        "item": item,
        "status": status,
        "esperado": esperado,
        "observado": observado,
        "recomendacao": recomendacao,
    }


def avaliar(retrato):
    """Transforma um retrato (real ou do exemplo) no prontuário completo."""
    exames = []

    ferramentas = retrato.get("ferramentas", [])
    if not ferramentas:
        exames.append(_exame(
            "ferramentas", "ferramentas esperadas", "info",
            "declaradas em .ara409.json ou inferidas de manifestos",
            "nenhuma declarada ou inferida",
            "Declare as ferramentas em .ara409.json para o exame ficar completo.",
        ))
    for f in ferramentas:
        minima = parse_versao(f.get("minimo")) if f.get("minimo") else None
        instalada = parse_versao(f.get("instalada")) if f.get("instalada") else None
        esperado = f">= {fmt_versao(minima)}" if minima else "instalada"
        if instalada is None:
            exames.append(_exame(
                "ferramentas", f["nome"], "erro", esperado, "não encontrada",
                f"Instale {f['nome']} {esperado} e rode o exame de novo.",
            ))
        elif minima and not versao_atende(instalada, minima):
            exames.append(_exame(
                "ferramentas", f["nome"], "erro", esperado, fmt_versao(instalada),
                f"Atualize {f['nome']} de {fmt_versao(instalada)} para {esperado}.",
            ))
        else:
            exames.append(_exame(
                "ferramentas", f["nome"], "ok", esperado, fmt_versao(instalada),
            ))

    portas = retrato.get("portas", [])
    if not portas:
        exames.append(_exame(
            "portas", "portas esperadas", "info",
            "declaradas em .ara409.json ou no compose",
            "nenhuma declarada",
            "Declare as portas em .ara409.json para conferir conflitos.",
        ))
    for p in portas:
        if p["ocupada"]:
            exames.append(_exame(
                "portas", f"porta {p['porta']}", "atencao", "livre", "ocupada",
                f"Algo já escuta na porta {p['porta']}: pare o processo ou troque a porta do projeto.",
            ))
        else:
            exames.append(_exame(
                "portas", f"porta {p['porta']}", "ok", "livre", "livre",
            ))

    variaveis = retrato.get("variaveis", [])
    if not variaveis:
        exames.append(_exame(
            "variaveis", "variáveis esperadas", "info",
            "listadas em .env.example ou .ara409.json",
            "nenhuma listada",
            "Liste as variáveis (só os nomes) em .env.example.",
        ))
    for v in variaveis:
        estado = v.get("estado", "presente" if v.get("presente") else "ausente")
        if estado == "presente":
            exames.append(_exame(
                "variaveis", v["nome"], "ok", "definida no ambiente", "presente",
            ))
        elif estado == "vazia":
            exames.append(_exame(
                "variaveis", v["nome"], "atencao", "definida no ambiente",
                "presente, mas vazia",
                f"Preencha {v['nome']} no seu ambiente (o valor nunca é lido aqui).",
            ))
        else:
            exames.append(_exame(
                "variaveis", v["nome"], "erro", "definida no ambiente", "ausente",
                f"Defina {v['nome']} no seu ambiente (o valor nunca é lido aqui).",
            ))

    for a in retrato.get("arquivos", []):
        observado = "presente" if a["presente"] else "ausente"
        if a.get("detalhe"):
            observado = f"presente ({a['detalhe']})"
        if a["presente"]:
            exames.append(_exame("arquivos", a["nome"], "ok", "presente", observado))
        else:
            status = "atencao" if a["nome"] in ("LICENSE", ".gitignore") else "erro"
            exames.append(_exame(
                "arquivos", a["nome"], status, "presente", observado,
                f"Adicione {a['nome']} à raiz do projeto.",
            ))

    for r in retrato.get("reprodutibilidade", []):
        situacao = r["situacao"]
        if situacao == "completo":
            status, rec = "ok", None
        elif situacao == "lock-sem-manifesto":
            status = "erro"
            rec = f"Lockfile órfão em {r['item']}: restaure o manifesto ou remova o lock."
        elif situacao in ("sem-lock", "sem-pin"):
            status = "atencao"
            rec = f"Fixe as dependências de {r['item']} (lockfile/versões exatas) para builds reproduzíveis."
        else:  # sem-lock-padrao, nenhum
            status, rec = "info", None
        exames.append(_exame(
            "reprodutibilidade", r["item"], status,
            "manifesto + lockfile", r["detalhe"], rec,
        ))

    contagem = {"ok": 0, "atencao": 0, "erro": 0, "info": 0}
    for e in exames:
        contagem[e["status"]] += 1
    avaliados = contagem["ok"] + contagem["atencao"] + contagem["erro"]
    nota = round(100.0 * (contagem["ok"] + 0.5 * contagem["atencao"]) / avaliados, 1) if avaliados else 100.0
    if contagem["erro"]:
        diagnostico = "precisa de tratamento"
    elif contagem["atencao"]:
        diagnostico = "atenção recomendada"
    else:
        diagnostico = "saudável"

    categorias = {}
    for chave, rotulo in ROTULOS_CATEGORIA.items():
        do_grupo = [e for e in exames if e["categoria"] == chave]
        ok = sum(1 for e in do_grupo if e["status"] == "ok")
        at = sum(1 for e in do_grupo if e["status"] == "atencao")
        er = sum(1 for e in do_grupo if e["status"] == "erro")
        total = ok + at + er
        categorias[chave] = {
            "rotulo": rotulo,
            "ok": ok,
            "atencao": at,
            "erro": er,
            "info": sum(1 for e in do_grupo if e["status"] == "info"),
            "nota": round(100.0 * (ok + 0.5 * at) / total, 1) if total else None,
        }

    prescricao = [e["recomendacao"] for e in exames if e["recomendacao"]]

    return {
        "projeto": retrato.get("projeto", "projeto"),
        "origem": retrato.get("origem", "pasta local"),
        "pasta": retrato.get("pasta"),
        "resumo": {
            "total": len(exames),
            "ok": contagem["ok"],
            "atencao": contagem["atencao"],
            "erro": contagem["erro"],
            "info": contagem["info"],
            "nota": nota,
            "diagnostico": diagnostico,
        },
        "categorias": categorias,
        "exames": exames,
        "prescricao": prescricao,
    }


# ------------------------------------------------------- exemplo embutido

EXEMPLO = {
    "projeto": "loja-exemplo",
    "origem": "exemplo embutido",
    "pasta": "examples/projeto-exemplo",
    "ferramentas": [
        {"nome": "python3", "minimo": "3.11", "instalada": "3.12.3"},
        {"nome": "node", "minimo": "20", "instalada": "18.19.0"},
        {"nome": "go", "minimo": "1.22", "instalada": None},
        {"nome": "git", "minimo": "2.40", "instalada": "2.43.0"},
    ],
    "portas": [
        {"porta": 3000, "ocupada": False},
        {"porta": 5432, "ocupada": True},
    ],
    "variaveis": [
        {"nome": "DATABASE_URL", "estado": "presente"},
        {"nome": "PORT", "estado": "presente"},
        {"nome": "API_KEY", "estado": "ausente"},
    ],
    "arquivos": [
        {"nome": "README", "presente": True},
        {"nome": "Makefile", "presente": True},
        {"nome": ".gitignore", "presente": True},
        {"nome": "LICENSE", "presente": True},
        {"nome": "lockfile", "presente": True, "detalhe": "package-lock.json"},
        {"nome": ".env.example", "presente": True},
    ],
    "reprodutibilidade": [
        {"item": "Node", "situacao": "completo",
         "detalhe": "package.json + package-lock.json"},
        {"item": "requirements.txt", "situacao": "sem-pin",
         "detalhe": "2 de 3 dependências sem =="},
        {"item": "Go", "situacao": "sem-lock",
         "detalhe": "go.mod sem go.sum"},
    ],
}


def demo():
    """Prontuário determinístico do exemplo embutido."""
    return avaliar(json.loads(json.dumps(EXEMPLO)))


def check(pasta, ambiente=None, versao_fn=None, porta_fn=None):
    return avaliar(coletar(pasta, ambiente=ambiente, versao_fn=versao_fn, porta_fn=porta_fn))


# --------------------------------------------------------------- relatório

CARIMBOS = {"ok": "[OK]", "atencao": "[ATENÇÃO]", "erro": "[FALHA]", "info": "[INFO]"}


def _fmt_nota(nota):
    if nota is None:
        return "—"
    texto = f"{nota:.1f}".replace(".", ",")
    return texto[:-2] if texto.endswith(",0") else texto


def relatorio_texto(prontuario):
    r = prontuario["resumo"]
    linhas = [
        "PRONTUÁRIO Nº 409 — CLÍNICA DO AMBIENTE",
        f"Paciente: {prontuario['projeto']}  ({prontuario['origem']})",
        f"Diagnóstico: {r['diagnostico']} — nota {_fmt_nota(r['nota'])}/100 "
        f"({r['ok']} ok, {r['atencao']} atenção, {r['erro']} falha, {r['info']} info)",
        "",
    ]
    for chave, rotulo in ROTULOS_CATEGORIA.items():
        grupo = [e for e in prontuario["exames"] if e["categoria"] == chave]
        if not grupo:
            continue
        nota = prontuario["categorias"][chave]["nota"]
        linhas.append(f"{rotulo} (nota {_fmt_nota(nota)})")
        for e in grupo:
            linhas.append(
                f"  {CARIMBOS[e['status']]:<9} {e['item']}: "
                f"esperado {e['esperado']}; observado {e['observado']}"
            )
        linhas.append("")
    if prontuario["prescricao"]:
        linhas.append("Prescrição")
        for i, item in enumerate(prontuario["prescricao"], 1):
            linhas.append(f"  {i}. {item}")
        linhas.append("")
    linhas.append("Ass.: Dr. Ambiente — valores de variáveis nunca são lidos.")
    return "\n".join(linhas) + "\n"


# ----------------------------------------------------------------- gráfico

def grafico_svg(prontuario=None):
    """Notas por categoria na prancheta (exemplo embutido, determinístico).

    Mesma identidade da web: prancheta de madeira com clipe metálico,
    folha pautada, caixinhas marcadas à mão e cada nota como um
    termômetro horizontal (bulbo + tubo com a coluna preenchida).
    """
    prontuario = prontuario or demo()
    largura, altura = 820, 460
    x_tubo, largura_tubo = 372, 262
    partes = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{largura}" height="{altura}" '
        f'viewBox="0 0 {largura} {altura}" role="img">',
        "<title>ARA 409 — notas do exame por categoria (exemplo embutido)</title>",
        "<defs>",
        '<linearGradient id="metal" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#e8ecec"/><stop offset=".4" stop-color="#b9c1c5"/>'
        '<stop offset=".65" stop-color="#8d979d"/><stop offset="1" stop-color="#c9cfd1"/>'
        "</linearGradient>",
        '<linearGradient id="madeira" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#8d7050"/><stop offset="1" stop-color="#6f5638"/>'
        "</linearGradient>",
        "</defs>",
        # parede de azulejos verde-hospitalar
        f'<rect width="{largura}" height="{altura}" fill="#a9bfae"/>',
    ]
    for x in range(0, largura, 92):
        partes.append(f'<line x1="{x}" y1="0" x2="{x}" y2="{altura}" stroke="#c4d4c7" stroke-width="3"/>')
    for y in range(0, altura, 92):
        partes.append(f'<line x1="0" y1="{y}" x2="{largura}" y2="{y}" stroke="#c4d4c7" stroke-width="3"/>')
    # prancheta + folha pautada
    partes += [
        '<rect x="70" y="34" width="680" height="404" rx="20" fill="url(#madeira)" '
        'stroke="#5d4830"/>',
        '<rect x="96" y="70" width="628" height="344" fill="#fffef8" '
        'stroke="#d8d2bd"/>',
        '<line x1="132" y1="70" x2="132" y2="414" stroke="#d99a92" stroke-width="2"/>',
    ]
    for y in range(150, 410, 32):
        partes.append(f'<line x1="104" y1="{y}" x2="716" y2="{y}" stroke="#d3e2d8"/>')
    # clipe metálico com alça, rebites e furo
    partes += [
        '<path d="M362 34 a48 34 0 0 1 96 0" fill="none" stroke="#8f979c" stroke-width="11"/>',
        '<rect x="318" y="30" width="184" height="46" rx="9" fill="url(#metal)" '
        'stroke="#6e777d"/>',
        '<circle cx="344" cy="53" r="7" fill="#aeb6ba" stroke="#646e74"/>',
        '<circle cx="476" cy="53" r="7" fill="#aeb6ba" stroke="#646e74"/>',
        '<rect x="392" y="45" width="36" height="16" rx="8" fill="#454f55"/>',
        # cabeçalho da ficha
        '<circle cx="162" cy="106" r="17" fill="none" stroke="#2e6f5e" stroke-width="2.5"/>',
        '<path d="M159 96 h6 v7 h7 v6 h-7 v7 h-6 v-7 h-7 v-6 h7 z" fill="#b23a2e"/>',
        '<text x="192" y="104" font-family="Georgia, serif" font-size="25" '
        'fill="#23473a">Prontuário nº 409 — notas por categoria</text>',
        '<text x="192" y="130" font-family="Georgia, serif" font-size="15.5" '
        'fill="#57705f">Paciente: loja-exemplo (exemplo embutido) · nota geral '
        f"{_fmt_nota(prontuario['resumo']['nota'])}/100 · "
        f"{xml_escape(prontuario['resumo']['diagnostico'])}</text>",
    ]
    y = 162
    for chave, rotulo in ROTULOS_CATEGORIA.items():
        nota = prontuario["categorias"][chave]["nota"] or 0
        if nota >= 90:
            cor, marca = "#257a45", "✓"
        elif nota >= 60:
            cor, marca = "#c07f14", "!"
        else:
            cor, marca = "#b23a2e", "✗"
        preenchido = round(largura_tubo * nota / 100.0, 1)
        # caixinha marcada à mão + rótulo
        partes.append(
            f'<rect x="148" y="{y}" width="22" height="22" fill="#ffffff" '
            'stroke="#4d6a5c" stroke-width="2"/>'
        )
        partes.append(
            f'<text x="159" y="{y + 19}" text-anchor="middle" '
            f'font-family="cursive" font-size="21" fill="{cor}">{marca}</text>'
        )
        partes.append(
            f'<text x="182" y="{y + 17}" font-family="Georgia, serif" '
            f'font-size="16.5" fill="#23473a">{xml_escape(rotulo)}</text>'
        )
        # termômetro horizontal: bulbo + tubo + coluna
        partes.append(
            f'<circle cx="{x_tubo}" cy="{y + 11}" r="13" fill="{cor}" '
            'stroke="#71837a" stroke-width="2.5"/>'
        )
        partes.append(
            f'<rect x="{x_tubo}" y="{y + 2}" width="{largura_tubo}" height="18" '
            'rx="9" fill="#eef3ee" stroke="#71837a" stroke-width="2.5"/>'
        )
        if preenchido > 0:
            partes.append(
                f'<rect x="{x_tubo + 3}" y="{y + 5}" '
                f'width="{max(preenchido - 3, 0)}" height="12" rx="6" fill="{cor}"/>'
            )
        for fracao in (0.25, 0.5, 0.75):
            tx = round(x_tubo + largura_tubo * fracao, 1)
            partes.append(
                f'<line x1="{tx}" y1="{y + 2}" x2="{tx}" y2="{y + 9}" stroke="#71837a"/>'
            )
        partes.append(
            f'<text x="{x_tubo + largura_tubo + 16}" y="{y + 17}" '
            'font-family="ui-monospace, monospace" font-size="16" fill="#23473a">'
            f"{_fmt_nota(nota)}</text>"
        )
        y += 44
    partes += [
        '<text x="148" y="402" font-family="Georgia, serif" font-size="13.5" '
        'fill="#57705f">Exame determinístico do exemplo embutido — '
        "a checagem real depende da máquina.</text>",
        '<g transform="rotate(-5 648 392)">'
        '<rect x="586" y="378" width="124" height="27" rx="4" fill="none" '
        'stroke="#2e6f5e" stroke-width="2.5"/>'
        '<text x="648" y="396" text-anchor="middle" '
        'font-family="ui-monospace, monospace" font-size="13" font-weight="bold" '
        'fill="#2e6f5e">CLÍNICA 409</text></g>',
        "</svg>",
    ]
    return "\n".join(partes) + "\n"


# --------------------------------------------------------------------- web

PAGINA = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ARA 409 — Ambiente · prontuário na prancheta</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 56px 16px 64px; color: #2f4038;
    font-family: Georgia, "Times New Roman", serif;
    /* parede de azulejos verde-hospitalar antigo */
    background-color: #a9bfae;
    background-image:
      linear-gradient(rgba(255,255,255,.28) 2px, transparent 2px),
      linear-gradient(90deg, rgba(255,255,255,.28) 2px, transparent 2px),
      linear-gradient(rgba(70,95,80,.20) 1px, transparent 1px),
      linear-gradient(90deg, rgba(70,95,80,.20) 1px, transparent 1px);
    background-size: 92px 92px, 92px 92px, 92px 92px, 92px 92px;
    background-position: 0 0, 0 0, 3px 3px, 3px 3px;
  }
  .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden;
             clip: rect(0 0 0 0); white-space: nowrap; }

  /* ---------- a prancheta ---------- */
  .prancheta {
    position: relative; max-width: 880px; margin: 0 auto;
    padding: 64px 28px 34px; border-radius: 20px;
    border: 1px solid #5d4830;
    background-color: #7d6242;
    background-image:
      radial-gradient(rgba(255,235,200,.14) 1px, transparent 1.6px),
      radial-gradient(rgba(40,26,12,.20) 1px, transparent 1.6px),
      linear-gradient(160deg, #8d7050, #6f5638 70%);
    background-size: 26px 26px, 34px 34px, 100% 100%;
    background-position: 0 0, 12px 18px, 0 0;
    box-shadow: 0 26px 44px rgba(38,52,44,.45), inset 0 1px 0 rgba(255,240,210,.35);
  }
  /* clipe metálico */
  .clipe {
    position: absolute; top: -26px; left: 50%; transform: translateX(-50%);
    width: 252px; height: 82px; z-index: 3;
  }
  .clipe .alca {
    position: absolute; top: 0; left: 50%; transform: translateX(-50%);
    width: 118px; height: 44px; border: 11px solid #8f979c; border-bottom: none;
    border-radius: 70px 70px 0 0;
    box-shadow: inset 0 2px 2px rgba(255,255,255,.7), 0 2px 3px rgba(0,0,0,.25);
  }
  .clipe .placa {
    position: absolute; bottom: 0; left: 0; right: 0; height: 52px;
    border-radius: 10px 10px 6px 6px; border: 1px solid #6e777d;
    background: linear-gradient(180deg, #e8ecec 0%, #c3cacc 34%, #98a1a6 58%,
                                #ccd2d4 82%, #7e888e 100%);
    box-shadow: 0 5px 9px rgba(30,40,34,.4), inset 0 1px 0 #fff;
  }
  .clipe .placa::before {
    content: ""; position: absolute; left: 18px; right: 18px; top: 12px;
    border-top: 2px solid rgba(90,100,106,.55);
    box-shadow: 0 22px 0 rgba(90,100,106,.45);
  }
  .clipe .rebite {
    position: absolute; bottom: 17px; width: 15px; height: 15px; border-radius: 50%;
    background: radial-gradient(circle at 35% 30%, #ffffff, #aeb6ba 55%, #6e777d);
    border: 1px solid #646e74; z-index: 1;
  }
  .clipe .rebite.esq { left: 26px; } .clipe .rebite.dir { right: 26px; }
  .clipe .furo {
    position: absolute; bottom: 15px; left: 50%; transform: translateX(-50%);
    width: 44px; height: 19px; border-radius: 10px; z-index: 1;
    background: linear-gradient(180deg, #596267, #394146);
    box-shadow: inset 0 2px 4px rgba(0,0,0,.65), 0 1px 0 rgba(255,255,255,.55);
  }

  /* ---------- a folha do prontuário ---------- */
  .papel {
    position: relative; transform: rotate(-.25deg);
    padding: 30px 40px 36px 76px;
    background-color: #fffef8;
    background-image:
      linear-gradient(90deg, transparent 54px, rgba(196,84,74,.5) 54px,
                      rgba(196,84,74,.5) 56px, transparent 56px),
      repeating-linear-gradient(180deg, transparent 0 31px, #d3e2d8 31px 32px);
    box-shadow: 0 8px 20px rgba(30,40,34,.35);
  }
  header { display: flex; align-items: flex-start; gap: 16px;
           border-bottom: 3px double #2e6f5e; padding-bottom: 14px; }
  .cruz { flex: 0 0 auto; margin-top: 2px; }
  .clinica { letter-spacing: .24em; font-size: 11.5px; text-transform: uppercase;
             color: #4d6a5c; }
  h1 { margin: 4px 0 2px; font-size: 33px; font-weight: normal; color: #23473a; }
  .slogan { font-style: italic; color: #57705f; margin: 0; }
  .numero { margin-left: auto; flex: 0 0 auto; border: 1.5px solid #2e6f5e;
            color: #2e6f5e; padding: 5px 12px; transform: rotate(2deg);
            font: 14px ui-monospace, monospace; background: rgba(238,245,238,.75); }

  .campos { display: grid; grid-template-columns: 1fr 1fr; gap: 4px 30px; margin: 16px 0 4px; }
  .campo { border-bottom: 1px dotted #9db3a4; padding: 5px 0; font-size: 16px;
           min-height: 32px; }
  .campo b { font-variant: small-caps; letter-spacing: .07em; color: #4d6a5c;
             font-weight: normal; }
  .campo .preenchido { font-family: "Segoe Print", "Bradley Hand", cursive;
                       color: #274b73; font-size: 16.5px; }

  /* tira de admissão destacável */
  .admissao { margin: 20px 0 2px; padding: 14px 16px; background: #eef4ec;
              border: 1.5px dashed #2e6f5e; }
  .admissao label { display: block; font-variant: small-caps; letter-spacing: .09em;
                    color: #2e6f5e; font-size: 14px; margin-bottom: 8px; }
  .admissao .linha { display: flex; gap: 10px; flex-wrap: wrap; }
  input[type=text] { flex: 1 1 300px; padding: 9px 12px;
                     font: 15px ui-monospace, monospace; color: #23473a;
                     border: 1px solid #9db3a4; background: #fffef8; }
  button { padding: 9px 18px; font: 15px Georgia, serif; cursor: pointer;
           border: 1.5px solid #2e6f5e; background: #2e6f5e; color: #fffef8; }
  button.secundario { background: transparent; color: #2e6f5e; }
  button:hover { filter: brightness(1.1); }
  button:focus-visible, input:focus-visible { outline: 3px solid #b23a2e; outline-offset: 2px; }
  #erro { color: #b23a2e; min-height: 1.25em; margin: 8px 0 0; }

  /* ---------- sinais vitais + termômetro ---------- */
  .sinais { display: grid; grid-template-columns: 168px 1fr; gap: 8px 26px;
            margin: 14px 0 6px; align-items: start; }
  .termometro-caixa { text-align: center; }
  .termometro { position: relative; width: 96px; height: 238px; margin: 0 auto; }
  .termometro .escala { position: absolute; right: 66px; top: 0; height: 186px;
                        display: flex; flex-direction: column; justify-content: space-between;
                        font: 11px ui-monospace, monospace; color: #57705f;
                        text-align: right; }
  .termometro .tubo {
    position: absolute; left: 38px; top: 0; width: 26px; height: 196px;
    border: 3px solid #71837a; border-bottom: none; border-radius: 14px 14px 0 0;
    background: linear-gradient(90deg, #eef3ee, #ffffff 45%, #dfe8df);
    overflow: hidden;
  }
  .termometro .tubo::after {
    content: ""; position: absolute; inset: 0;
    background: repeating-linear-gradient(180deg, transparent 0 17px,
                                          rgba(70,95,80,.45) 17px 18px);
  }
  #mercurio { position: absolute; left: 5px; right: 5px; bottom: 0; height: 0%;
              background: linear-gradient(90deg, #8f2418, #c93a2a 45%, #e0654f);
              border-radius: 6px 6px 0 0; transition: height .7s ease; }
  .termometro .bulbo {
    position: absolute; left: 24px; bottom: 0; width: 54px; height: 54px;
    border-radius: 50%; border: 3px solid #71837a;
    background: radial-gradient(circle at 36% 30%, #e88a76, #c93a2a 55%, #8f2418);
  }
  .nota-grande { font: 34px ui-monospace, monospace; color: #23473a; }
  .nota-grande small { font-size: 15px; color: #57705f; }
  .termometro-rotulo { font-variant: small-caps; letter-spacing: .1em;
                       color: #4d6a5c; font-size: 13px; margin-top: 2px; }

  .quadro h2, .grupo h2 { font-size: 19px; font-weight: normal; color: #23473a;
                           font-variant: small-caps; letter-spacing: .06em; }
  .quadro h2 { margin: 6px 0 4px; }
  .diagnostico { font-size: 18px; margin: 2px 0 10px; }
  .diagnostico strong { font-family: "Segoe Print", "Bradley Hand", cursive;
                        color: #8f2418; font-weight: normal; }
  ul.contagens { list-style: none; margin: 0; padding: 0; }
  ul.contagens li { display: flex; align-items: baseline; gap: 12px;
                    border-bottom: 1px dotted #c3d2c6; padding: 5px 0; font-size: 16px; }
  ul.contagens .n { font-family: "Segoe Print", "Bradley Hand", cursive;
                    font-size: 22px; min-width: 38px; text-align: right; }
  .legenda { color: #57705f; font-size: 14.5px; margin: 12px 0 0; }
  .ok { color: #257a45; } .atencao { color: #9c5f0c; }
  .erro { color: #b23a2e; } .info { color: #5d6d74; }

  /* ---------- ficha de exames: caixinhas marcadas à mão ---------- */
  .grupo h2 { display: flex; align-items: center; gap: 14px;
              border-bottom: 1.5px solid #2e6f5e; padding-bottom: 4px; margin: 26px 0 4px; }
  .grupo h2 .nota-cat { margin-left: auto; font-family: "Segoe Print", "Bradley Hand", cursive;
                        font-size: 17px; color: #274b73; border: 1.5px solid #274b73;
                        border-radius: 50%; padding: 2px 11px; transform: rotate(-4deg);
                        font-variant: normal; letter-spacing: 0; }
  ul.ficha { list-style: none; margin: 0; padding: 0; }
  ul.ficha li { display: grid; grid-template-columns: 36px 1fr; gap: 12px;
                align-items: center; padding: 7px 2px;
                border-bottom: 1px dotted #c3d2c6; }
  .caixa { width: 25px; height: 25px; border: 2px solid #4d6a5c; background: #fff;
           display: grid; place-items: center; }
  .caixa .marca { font-family: "Segoe Print", "Bradley Hand", cursive;
                  font-size: 27px; line-height: .8; transform: rotate(-7deg) translateY(-2px); }
  .exame-item { font: bold 15.5px ui-monospace, monospace; color: #23473a; }
  .exame-detalhe { color: #57705f; font-size: 15px; }
  .exame-detalhe .obs { font-family: ui-monospace, monospace; font-size: 14.5px; color: #2f4038; }

  /* ---------- bloco de receita ---------- */
  .receita {
    position: relative; margin: 34px 0 4px; padding: 20px 26px 22px 30px;
    transform: rotate(.4deg); border: 1px solid #c9d4c2;
    background-color: #fdfdf4;
    background-image: repeating-linear-gradient(180deg, transparent 0 29px,
                                                #bcd0e4 29px 30px);
    box-shadow: 0 6px 14px rgba(30,40,34,.22);
  }
  .receita::before { content: ""; position: absolute; top: 0; left: 0; right: 0;
                     border-top: 3px dotted #9db3a4; }
  .receita .rx { position: absolute; top: 8px; right: 22px; font-size: 52px;
                 font-style: italic; color: #2e6f5e; opacity: .85; }
  .receita .rx sub { font-size: 26px; }
  .receita h2 { margin: 0 0 8px; font-size: 19px; font-weight: normal;
                font-variant: small-caps; letter-spacing: .07em; color: #23473a; }
  ol.prescricao { margin: 0; padding-left: 26px;
                  font-family: "Segoe Print", "Bradley Hand", cursive;
                  font-size: 16.5px; color: #274b73; }
  ol.prescricao li { margin: 7px 0; line-height: 1.35; }
  .assinatura { display: flex; align-items: flex-end; justify-content: space-between;
                gap: 16px; margin-top: 22px; }
  .carimbo { display: inline-block; padding: 3px 12px; border: 2.5px solid #2e6f5e;
             border-radius: 4px; color: #2e6f5e; transform: rotate(-5deg);
             font: bold 12.5px ui-monospace, monospace; letter-spacing: .14em;
             text-transform: uppercase; opacity: .85; }
  .assina { font-family: "Segoe Print", "Bradley Hand", cursive; color: #274b73;
            font-size: 19px; border-bottom: 1px solid #9db3a4; padding: 0 8px 2px 34px; }
  .privacidade { font-size: 14px; color: #57705f; margin: 24px 0 0;
                 border-top: 1px dotted #9db3a4; padding-top: 12px; }

  @media (prefers-reduced-motion: reduce) { #mercurio { transition: none; } }
  @media (max-width: 680px) {
    body { padding: 48px 8px 40px; }
    .prancheta { padding: 58px 10px 18px; }
    .clipe { width: 200px; }
    .papel { padding: 24px 18px 28px; background-image:
      repeating-linear-gradient(180deg, transparent 0 31px, #d3e2d8 31px 32px); }
    .campos { grid-template-columns: 1fr; }
    .sinais { grid-template-columns: 128px 1fr; gap: 8px 14px; }
    h1 { font-size: 26px; } .numero { display: none; }
    .receita { padding: 18px 16px; }
  }
</style>
</head>
<body>
<main class="prancheta" aria-label="Prontuário do ambiente na prancheta">
  <div class="clipe" aria-hidden="true">
    <span class="alca"></span><span class="placa"></span>
    <span class="rebite esq"></span><span class="rebite dir"></span>
    <span class="furo"></span>
  </div>
  <div class="papel">
    <header>
      <svg class="cruz" width="46" height="46" viewBox="0 0 46 46" aria-hidden="true">
        <circle cx="23" cy="23" r="21" fill="none" stroke="#2e6f5e" stroke-width="2.5"/>
        <path d="M19 11 h8 v8 h8 v8 h-8 v8 h-8 v-8 h-8 v-8 h8 z" fill="#b23a2e"/>
      </svg>
      <div>
        <div class="clinica">Clínica do Ambiente · dev local e privado</div>
        <h1>ARA 409 — Ambiente</h1>
        <p class="slogan">O ambiente, em exame.</p>
      </div>
      <span class="numero">ficha nº 409</span>
    </header>

    <section class="campos" aria-label="Identificação do paciente">
      <div class="campo"><b>Paciente:</b> <span class="preenchido" id="paciente">—</span></div>
      <div class="campo"><b>Origem:</b> <span class="preenchido" id="origem">—</span></div>
      <div class="campo"><b>Leito:</b> <span class="preenchido">127.0.0.1:4090</span></div>
      <div class="campo"><b>Médico:</b> <span class="preenchido">Dr. Ambiente</span></div>
    </section>

    <form class="admissao" id="admissao">
      <label for="pasta">Admissão — caminho da pasta do projeto a examinar</label>
      <div class="linha">
        <input type="text" id="pasta" autocomplete="off" spellcheck="false"
               placeholder="/home/voce/meu-projeto">
        <button type="submit" id="examinar">Examinar pasta</button>
        <button type="button" id="exemplo" class="secundario">Ver exemplo embutido</button>
      </div>
      <p id="erro" role="alert"></p>
    </form>

    <section class="sinais" aria-label="Sinais vitais e nota">
      <div class="termometro-caixa">
        <div class="termometro" id="termometro" role="img"
             aria-label="Termômetro da nota geral: aguardando exame">
          <div class="escala" aria-hidden="true">
            <span>100</span><span>75</span><span>50</span><span>25</span><span>0</span>
          </div>
          <div class="tubo"><div id="mercurio"></div></div>
          <div class="bulbo"></div>
        </div>
        <div class="nota-grande"><span id="nota">—</span><small>/100</small></div>
        <div class="termometro-rotulo">temperatura do ambiente</div>
      </div>
      <div class="quadro">
        <h2>Sinais vitais</h2>
        <p class="diagnostico">Diagnóstico: <strong id="diagnostico">—</strong></p>
        <ul class="contagens">
          <li><span class="n ok" id="s-ok">–</span> exames com ✓ (ok)</li>
          <li><span class="n atencao" id="s-atencao">–</span> exames com ! (atenção)</li>
          <li><span class="n erro" id="s-erro">–</span> exames com ✗ (falha)</li>
          <li><span class="n" id="s-total">–</span> exames no total</li>
        </ul>
        <p class="legenda">Cada exame da ficha abaixo recebe sua caixinha marcada
          à mão: <span class="ok">✓</span> aprovado, <span class="atencao">!</span>
          atenção, <span class="erro">✗</span> reprovado,
          <span class="info">i</span> só informação.</p>
      </div>
    </section>

    <div id="categorias"></div>

    <section class="receita" aria-labelledby="receita-titulo">
      <span class="rx" aria-hidden="true">R<sub>x</sub></span>
      <h2 id="receita-titulo">Receita — prescrição</h2>
      <ol class="prescricao" id="prescricao"></ol>
      <div class="assinatura">
        <span class="carimbo">carimbo · clínica 409</span>
        <span class="assina">Dr. Ambiente</span>
      </div>
    </section>

    <p class="privacidade">Privacidade: o prontuário não sai desta prancheta —
      tudo roda nesta máquina (127.0.0.1). Variáveis de ambiente são conferidas
      só pela presença; valores nunca são lidos, exibidos ou enviados.
      Nenhuma rede externa é acessada.</p>
  </div>
</main>
<script>
"use strict";
const ROTULOS = {ok: "ok", atencao: "atenção", erro: "falha", info: "info"};
const MARCAS = {ok: "✓", atencao: "!", erro: "✗", info: "i"};
function el(tag, texto, classe) {
  const n = document.createElement(tag);
  if (texto != null) n.textContent = texto;
  if (classe) n.className = classe;
  return n;
}
function fmtNota(n) { return n == null ? "—" : String(n).replace(".", ","); }
function mostrar(p) {
  document.getElementById("erro").textContent = "";
  document.getElementById("paciente").textContent = p.projeto;
  document.getElementById("origem").textContent =
    p.origem + (p.pasta ? " · " + p.pasta : "");
  document.getElementById("diagnostico").textContent = p.resumo.diagnostico;
  document.getElementById("nota").textContent = fmtNota(p.resumo.nota);
  document.getElementById("mercurio").style.height =
    Math.max(0, Math.min(100, p.resumo.nota)) + "%";
  document.getElementById("termometro").setAttribute("aria-label",
    "Termômetro da nota geral: " + fmtNota(p.resumo.nota) + " de 100 — " +
    p.resumo.diagnostico);
  document.getElementById("s-ok").textContent = p.resumo.ok;
  document.getElementById("s-atencao").textContent = p.resumo.atencao;
  document.getElementById("s-erro").textContent = p.resumo.erro;
  document.getElementById("s-total").textContent = p.resumo.total;

  const caixa = document.getElementById("categorias");
  caixa.replaceChildren();
  for (const [chave, cat] of Object.entries(p.categorias)) {
    const exames = p.exames.filter(e => e.categoria === chave);
    if (!exames.length) continue;
    const secao = el("section", null, "grupo");
    const titulo = el("h2", cat.rotulo);
    titulo.appendChild(el("span", "nota " + fmtNota(cat.nota), "nota-cat"));
    secao.appendChild(titulo);
    const lista = el("ul", null, "ficha");
    for (const e of exames) {
      const li = el("li");
      const caixinha = el("span", null, "caixa");
      caixinha.setAttribute("aria-hidden", "true");
      caixinha.appendChild(el("span", MARCAS[e.status] || "?", "marca " + e.status));
      li.appendChild(caixinha);
      const texto = el("div");
      texto.appendChild(el("span", e.item, "exame-item"));
      texto.appendChild(el("span", " — " + (ROTULOS[e.status] || e.status), "sr-only"));
      const detalhe = el("div", null, "exame-detalhe");
      detalhe.appendChild(document.createTextNode("esperado " + e.esperado + " · observado "));
      detalhe.appendChild(el("span", e.observado, "obs"));
      texto.appendChild(detalhe);
      li.appendChild(texto);
      lista.appendChild(li);
    }
    secao.appendChild(lista);
    caixa.appendChild(secao);
  }

  const receita = document.getElementById("prescricao");
  receita.replaceChildren();
  if (!p.prescricao.length) {
    receita.appendChild(el("li", "Nenhuma — ambiente saudável. Volte em seis meses."));
  }
  for (const item of p.prescricao) receita.appendChild(el("li", item));
}
async function buscar(url, opcoes) {
  try {
    const resp = await fetch(url, opcoes);
    const dados = await resp.json();
    if (!resp.ok) throw new Error(dados.erro || ("HTTP " + resp.status));
    mostrar(dados);
  } catch (e) {
    document.getElementById("erro").textContent = "Não deu para examinar: " + e.message;
  }
}
document.getElementById("exemplo").addEventListener("click", () => buscar("/api/demo"));
document.getElementById("admissao").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const pasta = document.getElementById("pasta").value.trim();
  if (!pasta) {
    document.getElementById("erro").textContent = "Informe o caminho da pasta do projeto.";
    return;
  }
  buscar("/api/check", {method: "POST", headers: {"Content-Type": "application/json"},
                        body: JSON.stringify({pasta})});
});
buscar("/api/demo");
</script>
</body>
</html>
"""


def _json_bytes(dados):
    return json.dumps(dados, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"


class Manipulador(BaseHTTPRequestHandler):
    server_version = "ARA409/" + VERSAO

    def log_message(self, formato, *args):  # silêncio: prontuário é privado
        pass

    def _responder(self, codigo, corpo, tipo="application/json; charset=utf-8"):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def _erro(self, codigo, mensagem):
        self._responder(codigo, _json_bytes({"erro": mensagem}))

    def _check(self, pasta):
        if not pasta or not isinstance(pasta, str):
            return self._erro(400, 'informe "pasta" com o caminho do projeto')
        try:
            prontuario = check(pasta)
        except ValueError as exc:
            return self._erro(400, str(exc))
        self._responder(200, _json_bytes(prontuario))

    def do_GET(self):
        rota = urlparse(self.path)
        if rota.path == "/":
            self._responder(200, PAGINA.encode("utf-8"), "text/html; charset=utf-8")
        elif rota.path == "/api/demo":
            self._responder(200, _json_bytes(demo()))
        elif rota.path == "/api/saude":
            self._responder(200, _json_bytes(
                {"ok": True, "servico": "ara409", "versao": VERSAO, "porta": PORTA_PADRAO}
            ))
        elif rota.path == "/api/check":
            params = parse_qs(rota.query)
            pasta = (params.get("pasta") or params.get("path") or [None])[0]
            self._check(pasta)
        elif rota.path == "/api/grafico.svg":
            self._responder(200, grafico_svg().encode("utf-8"), "image/svg+xml; charset=utf-8")
        else:
            self._erro(404, f"rota não encontrada: {rota.path}")

    def do_POST(self):
        rota = urlparse(self.path)
        if rota.path != "/api/check":
            if rota.path in ("/", "/api/demo", "/api/saude", "/api/grafico.svg"):
                return self._erro(405, "método não permitido nesta rota")
            return self._erro(404, f"rota não encontrada: {rota.path}")
        try:
            tamanho = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._erro(400, "Content-Length inválido")
        if tamanho > 65536:
            return self._erro(400, "corpo grande demais")
        bruto = self.rfile.read(tamanho) if tamanho else b""
        try:
            dados = json.loads(bruto.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return self._erro(400, "corpo deve ser JSON válido")
        if not isinstance(dados, dict):
            return self._erro(400, "corpo deve ser um objeto JSON")
        if dados.get("exemplo") is True:
            return self._responder(200, _json_bytes(demo()))
        self._check(dados.get("pasta") or dados.get("path"))

    def _metodo_nao_permitido(self):
        self._erro(405, "método não permitido")

    do_PUT = _metodo_nao_permitido
    do_DELETE = _metodo_nao_permitido
    do_PATCH = _metodo_nao_permitido
    do_HEAD = _metodo_nao_permitido
    do_OPTIONS = _metodo_nao_permitido


def criar_servidor(porta=PORTA_PADRAO):
    """Servidor só em 127.0.0.1 — o prontuário não sai da máquina."""
    return ThreadingHTTPServer((HOST, porta), Manipulador)


def serve(porta=PORTA_PADRAO):
    servidor = criar_servidor(porta)
    print(f"ARA 409 — Ambiente em http://{HOST}:{porta} (Ctrl+C para sair)", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nConsulta encerrada.")
    finally:
        servidor.server_close()
    return 0


# --------------------------------------------------------------------- CLI

AJUDA = """ARA 409 — Ambiente · O ambiente, em exame.

Uso:
  ara409 demo [--json]        prontuário determinístico do exemplo embutido
  ara409 check [pasta] [--json]
                              examina uma pasta de projeto (padrão: .)
  ara409 serve [--porta N]    prontuário web em http://127.0.0.1:4090
  ara409 grafico              imprime o gráfico SVG das notas do exemplo
  ara409 help                 esta ajuda
  ara409 --version            versão

O exame confere ferramentas e versões (declaradas em .ara409.json ou
inferidas de package.json, pyproject.toml, go.mod, pom.xml etc.),
portas ocupadas (connect local), variáveis de .env.example (só
presença/ausência — valores nunca são lidos), arquivos de setup e
reprodutibilidade (manifesto × lockfile). Sem rede externa.

Códigos de saída: 0 saudável ou só atenção · 1 há falha no check ·
2 uso inválido ou pasta/config inválida.
"""


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("help", "--help", "-h"):
        print(AJUDA, end="")
        return 0
    comando, resto = argv[0], argv[1:]
    if comando in ("--version", "-V", "version"):
        print(f"ara409 {VERSAO}")
        return 0
    if comando == "demo":
        if resto not in ([], ["--json"]):
            print("uso: ara409 demo [--json]", file=sys.stderr)
            return 2
        prontuario = demo()
        if resto == ["--json"]:
            sys.stdout.write(_json_bytes(prontuario).decode("utf-8"))
        else:
            sys.stdout.write(relatorio_texto(prontuario))
        return 0
    if comando == "check":
        quer_json = "--json" in resto
        posicionais = [a for a in resto if a != "--json"]
        if len(posicionais) > 1 or any(a.startswith("-") for a in posicionais):
            print("uso: ara409 check [pasta] [--json]", file=sys.stderr)
            return 2
        pasta = posicionais[0] if posicionais else "."
        try:
            prontuario = check(pasta)
        except ValueError as exc:
            print(f"ara409: {exc}", file=sys.stderr)
            return 2
        if quer_json:
            sys.stdout.write(_json_bytes(prontuario).decode("utf-8"))
        else:
            sys.stdout.write(relatorio_texto(prontuario))
        return 1 if prontuario["resumo"]["erro"] else 0
    if comando == "serve":
        porta = PORTA_PADRAO
        if resto:
            if len(resto) == 2 and resto[0] == "--porta" and resto[1].isdigit():
                porta = int(resto[1])
            else:
                print("uso: ara409 serve [--porta N]", file=sys.stderr)
                return 2
        return serve(porta)
    if comando == "grafico":
        if resto:
            print("uso: ara409 grafico", file=sys.stderr)
            return 2
        sys.stdout.write(grafico_svg())
        return 0
    print(f"ara409: comando desconhecido: {comando}\n\n{AJUDA}", file=sys.stderr, end="")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
