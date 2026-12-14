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
    """Gráfico determinístico das notas por categoria (exemplo embutido)."""
    prontuario = prontuario or demo()
    largura, altura = 820, 460
    x0, largura_max = 250, 430
    cores = {"ferramentas": "#2e6f5e", "portas": "#b07d2b", "variaveis": "#8a4b3a",
             "arquivos": "#3f6212", "reprodutibilidade": "#5b5f8a"}
    partes = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{largura}" height="{altura}" '
        f'viewBox="0 0 {largura} {altura}" role="img">',
        "<title>ARA 409 — notas do exame por categoria (exemplo embutido)</title>",
        f'<rect width="{largura}" height="{altura}" fill="#f7f2e4"/>',
        f'<rect x="18" y="18" width="{largura - 36}" height="{altura - 36}" fill="#fffdf4" stroke="#c9bfa5"/>',
    ]
    for y in range(120, altura - 40, 34):
        partes.append(f'<line x1="40" y1="{y}" x2="{largura - 40}" y2="{y}" stroke="#e7dfc9"/>')
    partes.append(
        '<text x="48" y="64" font-family="Georgia, serif" font-size="27" fill="#33413a">'
        "Prontuário nº 409 — notas por categoria</text>"
    )
    partes.append(
        '<text x="48" y="92" font-family="Georgia, serif" font-size="16" fill="#6b7263">'
        "Paciente: loja-exemplo (exemplo embutido) · nota geral "
        f"{_fmt_nota(prontuario['resumo']['nota'])}/100</text>"
    )
    y = 140
    for chave, rotulo in ROTULOS_CATEGORIA.items():
        nota = prontuario["categorias"][chave]["nota"] or 0
        largura_barra = round(largura_max * nota / 100.0, 1)
        partes.append(
            f'<text x="{x0 - 14}" y="{y + 17}" text-anchor="end" '
            f'font-family="Georgia, serif" font-size="17" fill="#33413a">{xml_escape(rotulo)}</text>'
        )
        partes.append(
            f'<rect x="{x0}" y="{y}" width="{largura_max}" height="24" fill="#eee5cf"/>'
        )
        partes.append(
            f'<rect x="{x0}" y="{y}" width="{largura_barra}" height="24" fill="{cores[chave]}"/>'
        )
        partes.append(
            f'<text x="{x0 + largura_max + 14}" y="{y + 17}" '
            f'font-family="ui-monospace, monospace" font-size="16" fill="#33413a">'
            f"{_fmt_nota(nota)}</text>"
        )
        y += 56
    partes.append(
        f'<text x="48" y="{altura - 34}" font-family="Georgia, serif" font-size="14" '
        'fill="#6b7263">Carimbo: exame determinístico do exemplo embutido — '
        "a checagem real depende da máquina.</text>"
    )
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


# --------------------------------------------------------------------- web

PAGINA = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ARA 409 — Ambiente · prontuário</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; background: #e9e2cf; color: #33413a;
         font-family: Georgia, "Times New Roman", serif; padding: 28px 16px 48px; }
  .ficha { max-width: 920px; margin: 0 auto; background: #fffdf4;
           border: 1px solid #c9bfa5; box-shadow: 0 10px 28px rgba(80,70,40,.18);
           padding: 34px 42px 40px; position: relative; }
  .ficha::before { content: ""; position: absolute; left: 54px; top: 0; bottom: 0;
                   border-left: 1px solid #e3b7b0; }
  header { border-bottom: 3px double #8a9a8c; padding-bottom: 14px; margin-left: 34px; }
  .clinica { letter-spacing: .22em; font-size: 12px; text-transform: uppercase; color: #6b7263; }
  h1 { margin: 6px 0 2px; font-size: 34px; font-weight: normal; }
  .slogan { font-style: italic; color: #5c6a5f; margin: 0; }
  .numero { float: right; border: 1px solid #8a9a8c; padding: 6px 12px;
            font-family: ui-monospace, monospace; font-size: 14px; background: #f7f2e4; }
  main { margin-left: 34px; }
  .campos { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 28px; margin: 18px 0 6px; }
  .campo { border-bottom: 1px dotted #b9ac8a; padding: 4px 0; font-size: 16px; }
  .campo b { font-variant: small-caps; letter-spacing: .06em; color: #5c6a5f; font-weight: normal; }
  .controles { display: flex; gap: 10px; flex-wrap: wrap; margin: 20px 0 4px; }
  input[type=text] { flex: 1 1 300px; padding: 9px 12px; font: 15px ui-monospace, monospace;
                     border: 1px solid #b9ac8a; background: #fffef9; color: #33413a; }
  button { padding: 9px 18px; font: 15px Georgia, serif; cursor: pointer;
           border: 1px solid #2e6f5e; background: #2e6f5e; color: #fffdf4; }
  button.secundario { background: transparent; color: #2e6f5e; }
  button:hover { filter: brightness(1.08); }
  .sinais { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin: 22px 0; }
  .sinal { border: 1px solid #d8cdae; background: #fbf7ea; padding: 12px 14px; text-align: center; }
  .sinal .valor { font-size: 30px; font-family: ui-monospace, monospace; }
  .sinal .rotulo { font-variant: small-caps; letter-spacing: .08em; color: #6b7263; font-size: 13px; }
  h2 { font-size: 20px; font-weight: normal; border-bottom: 1px solid #d8cdae;
       padding-bottom: 4px; margin: 26px 0 10px; }
  table { width: 100%; border-collapse: collapse; font-size: 15.5px; }
  th { text-align: left; font-variant: small-caps; letter-spacing: .06em; color: #5c6a5f;
       font-weight: normal; border-bottom: 1px solid #b9ac8a; padding: 6px 8px; }
  td { padding: 7px 8px; border-bottom: 1px dotted #ddd2b4; vertical-align: middle; }
  td.mono, .mono { font-family: ui-monospace, monospace; font-size: 14.5px; }
  .carimbo { display: inline-block; padding: 2px 10px; border: 2px solid currentColor;
             border-radius: 3px; font: bold 12.5px ui-monospace, monospace; letter-spacing: .12em;
             transform: rotate(-3deg); text-transform: uppercase; white-space: nowrap; }
  .ok { color: #2e7d4f; } .atencao { color: #a86a12; }
  .erro { color: #b23a2e; } .info { color: #6b7263; }
  ol.prescricao li { margin: 6px 0; }
  .assinatura { margin-top: 34px; text-align: right; font-style: italic; color: #5c6a5f; }
  .nota-privacidade { font-size: 14px; color: #6b7263; border-top: 1px dotted #b9ac8a;
                      margin-top: 26px; padding-top: 12px; }
  #erro { color: #b23a2e; min-height: 1.2em; }
  @media (max-width: 640px) {
    .ficha { padding: 24px 18px 30px; } .ficha::before { display: none; }
    header, main { margin-left: 0; } .campos, .sinais { grid-template-columns: 1fr 1fr; }
  }
</style>
</head>
<body>
<div class="ficha">
  <header>
    <span class="numero">ficha nº 409</span>
    <div class="clinica">Clínica do Ambiente · dev local e privado</div>
    <h1>ARA 409 — Ambiente</h1>
    <p class="slogan">O ambiente, em exame.</p>
  </header>
  <main>
    <div class="campos">
      <div class="campo"><b>Paciente:</b> <span id="paciente">—</span></div>
      <div class="campo"><b>Origem:</b> <span id="origem">—</span></div>
      <div class="campo"><b>Diagnóstico:</b> <span id="diagnostico">—</span></div>
      <div class="campo"><b>Nota geral:</b> <span id="nota" class="mono">—</span></div>
    </div>

    <div class="controles">
      <input type="text" id="pasta" placeholder="caminho da pasta do projeto (ex.: /home/voce/projeto)"
             aria-label="caminho da pasta do projeto">
      <button id="examinar">Examinar pasta</button>
      <button id="exemplo" class="secundario">Ver exemplo embutido</button>
    </div>
    <p id="erro" role="alert"></p>

    <div class="sinais">
      <div class="sinal"><div class="valor ok" id="s-ok">–</div><div class="rotulo">ok</div></div>
      <div class="sinal"><div class="valor atencao" id="s-atencao">–</div><div class="rotulo">atenção</div></div>
      <div class="sinal"><div class="valor erro" id="s-erro">–</div><div class="rotulo">falha</div></div>
      <div class="sinal"><div class="valor" id="s-total">–</div><div class="rotulo">exames</div></div>
    </div>

    <div id="categorias"></div>

    <h2>Prescrição</h2>
    <ol class="prescricao" id="prescricao"></ol>
    <p class="assinatura">Ass.: Dr. Ambiente</p>
    <p class="nota-privacidade">Privacidade: tudo roda nesta máquina (127.0.0.1).
      Variáveis de ambiente são conferidas só pela presença — valores nunca são
      lidos, exibidos ou enviados. Nenhuma rede externa é acessada.</p>
  </main>
</div>
<script>
"use strict";
const ROTULOS = {ok: "ok", atencao: "atenção", erro: "falha", info: "info"};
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
  document.getElementById("origem").textContent = p.origem + (p.pasta ? " · " + p.pasta : "");
  document.getElementById("diagnostico").textContent = p.resumo.diagnostico;
  document.getElementById("nota").textContent = fmtNota(p.resumo.nota) + "/100";
  document.getElementById("s-ok").textContent = p.resumo.ok;
  document.getElementById("s-atencao").textContent = p.resumo.atencao;
  document.getElementById("s-erro").textContent = p.resumo.erro;
  document.getElementById("s-total").textContent = p.resumo.total;
  const caixa = document.getElementById("categorias");
  caixa.replaceChildren();
  for (const [chave, cat] of Object.entries(p.categorias)) {
    const exames = p.exames.filter(e => e.categoria === chave);
    if (!exames.length) continue;
    caixa.appendChild(el("h2", cat.rotulo + " — nota " + fmtNota(cat.nota)));
    const tabela = el("table");
    const cab = el("tr");
    for (const t of ["Exame", "Esperado", "Observado", "Carimbo"]) cab.appendChild(el("th", t));
    tabela.appendChild(cab);
    for (const e of exames) {
      const tr = el("tr");
      tr.appendChild(el("td", e.item, "mono"));
      tr.appendChild(el("td", e.esperado));
      tr.appendChild(el("td", e.observado, "mono"));
      const td = el("td");
      td.appendChild(el("span", ROTULOS[e.status] || e.status, "carimbo " + e.status));
      tr.appendChild(td);
      tabela.appendChild(tr);
    }
    caixa.appendChild(tabela);
  }
  const lista = document.getElementById("prescricao");
  lista.replaceChildren();
  if (!p.prescricao.length) lista.appendChild(el("li", "Nenhuma — ambiente saudável. Volte em seis meses."));
  for (const item of p.prescricao) lista.appendChild(el("li", item));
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
document.getElementById("examinar").addEventListener("click", () => {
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
