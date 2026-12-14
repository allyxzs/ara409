#!/usr/bin/env python3
"""Testes do ARA 409 — Ambiente (unittest, só stdlib, sem rede externa)."""
import http.client
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import ara409


def escrever(pasta, nome, conteudo=""):
    caminho = Path(pasta) / nome
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo, encoding="utf-8")
    return caminho


def exame(prontuario, categoria, item):
    for e in prontuario["exames"]:
        if e["categoria"] == categoria and e["item"] == item:
            return e
    raise AssertionError(f"exame não encontrado: {categoria}/{item}")


class TestVersoes(unittest.TestCase):
    def test_parse_simples(self):
        self.assertEqual(ara409.parse_versao("Python 3.12.3"), (3, 12, 3))

    def test_parse_go(self):
        self.assertEqual(ara409.parse_versao("go version go1.22.1 linux/amd64"), (1, 22, 1))

    def test_parse_node(self):
        self.assertEqual(ara409.parse_versao("v20.11.0"), (20, 11, 0))

    def test_parse_sem_versao(self):
        self.assertIsNone(ara409.parse_versao("sem números aqui"))
        self.assertIsNone(ara409.parse_versao(None))

    def test_atende_igual(self):
        self.assertTrue(ara409.versao_atende((3, 11), (3, 11)))

    def test_atende_maior_com_preenchimento(self):
        self.assertTrue(ara409.versao_atende((20,), (20, 0, 0)))
        self.assertTrue(ara409.versao_atende((3, 12, 3), (3, 11)))

    def test_nao_atende(self):
        self.assertFalse(ara409.versao_atende((18, 19, 0), (20,)))
        self.assertFalse(ara409.versao_atende(None, (1,)))

    def test_intervalo_maior_igual(self):
        self.assertEqual(ara409.versao_minima_de_intervalo(">=20"), (20,))
        self.assertEqual(ara409.versao_minima_de_intervalo(">=3.11,<4"), (3, 11))

    def test_intervalo_caret_e_x(self):
        self.assertEqual(ara409.versao_minima_de_intervalo("^18.2.0"), (18, 2, 0))
        self.assertEqual(ara409.versao_minima_de_intervalo("20.x"), (20,))

    def test_intervalo_vazio(self):
        self.assertIsNone(ara409.versao_minima_de_intervalo(""))
        self.assertIsNone(ara409.versao_minima_de_intervalo(None))

    def test_aliases(self):
        self.assertEqual(ara409.nome_canonico("python"), "python3")
        self.assertEqual(ara409.nome_canonico("NodeJS"), "node")
        self.assertEqual(ara409.nome_canonico("golang"), "go")
        self.assertEqual(ara409.nome_canonico("openjdk"), "java")


class TestEnvExample(unittest.TestCase):
    def test_chaves(self):
        texto = "# comentário\nDATABASE_URL=postgres://x\n\nexport PORT=3000\nAPI_KEY=\n"
        self.assertEqual(
            ara409.chaves_env_example(texto), ["DATABASE_URL", "PORT", "API_KEY"]
        )

    def test_ignora_linhas_invalidas_e_duplicadas(self):
        texto = "1INVALIDA=x\nSEM_IGUAL\nOK=1\nOK=2\n"
        self.assertEqual(ara409.chaves_env_example(texto), ["OK"])

    def test_valores_nunca_aparecem(self):
        chaves = ara409.chaves_env_example("SEGREDO=valor-super-secreto\n")
        self.assertNotIn("valor-super-secreto", json.dumps(chaves))


class TestDemo(unittest.TestCase):
    def setUp(self):
        self.p = ara409.demo()

    def test_resumo_ancora(self):
        r = self.p["resumo"]
        self.assertEqual(
            (r["total"], r["ok"], r["atencao"], r["erro"], r["info"]),
            (18, 12, 3, 3, 0),
        )
        self.assertEqual(r["nota"], 75.0)
        self.assertEqual(r["diagnostico"], "precisa de tratamento")

    def test_notas_por_categoria(self):
        notas = {k: v["nota"] for k, v in self.p["categorias"].items()}
        self.assertEqual(
            notas,
            {
                "ferramentas": 50.0,
                "portas": 75.0,
                "variaveis": 66.7,
                "arquivos": 100.0,
                "reprodutibilidade": 66.7,
            },
        )

    def test_deterministica(self):
        self.assertEqual(ara409.demo(), ara409.demo())
        self.assertEqual(ara409.relatorio_texto(ara409.demo()),
                         ara409.relatorio_texto(ara409.demo()))

    def test_carimbos_do_exemplo(self):
        self.assertEqual(exame(self.p, "ferramentas", "python3")["status"], "ok")
        self.assertEqual(exame(self.p, "ferramentas", "node")["status"], "erro")
        self.assertEqual(exame(self.p, "ferramentas", "go")["observado"], "não encontrada")
        self.assertEqual(exame(self.p, "portas", "porta 5432")["status"], "atencao")
        self.assertEqual(exame(self.p, "portas", "porta 3000")["status"], "ok")
        self.assertEqual(exame(self.p, "variaveis", "API_KEY")["status"], "erro")

    def test_prescricao_tem_uma_por_problema(self):
        # 3 falhas + 3 atenções, todas com recomendação.
        self.assertEqual(len(self.p["prescricao"]), 6)

    def test_relatorio_texto(self):
        texto = ara409.relatorio_texto(self.p)
        self.assertIn("PRONTUÁRIO Nº 409", texto)
        self.assertIn("loja-exemplo", texto)
        self.assertIn("[FALHA]", texto)
        self.assertIn("nota 75/100", texto)


class TestColeta(unittest.TestCase):
    def check_fake(self, pasta, ambiente=None, versoes=None, portas_ocupadas=()):
        versoes = versoes or {}
        return ara409.check(
            pasta,
            ambiente={} if ambiente is None else ambiente,
            versao_fn=lambda nome, comando=None: versoes.get(nome),
            porta_fn=lambda porta: porta in portas_ocupadas,
        )

    def test_pasta_inexistente(self):
        with self.assertRaises(ValueError):
            ara409.check("/tmp/ara409-pasta-que-nao-existe-409")

    def test_infere_node_do_package_json(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "package.json",
                     json.dumps({"engines": {"node": ">=20", "npm": ">=10"}}))
            p = self.check_fake(tmp, versoes={"node": (20, 11, 0), "npm": (10, 2, 0)})
            self.assertEqual(exame(p, "ferramentas", "node")["status"], "ok")
            self.assertEqual(exame(p, "ferramentas", "node")["esperado"], ">= 20")
            self.assertEqual(exame(p, "ferramentas", "npm")["status"], "ok")

    def test_infere_python_do_pyproject(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "pyproject.toml",
                     '[project]\nname = "x"\nrequires-python = ">=3.11"\n')
            p = self.check_fake(tmp, versoes={"python3": (3, 10, 0)})
            self.assertEqual(exame(p, "ferramentas", "python3")["status"], "erro")

    def test_infere_go_do_go_mod(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "go.mod", "module x\n\ngo 1.22\n")
            escrever(tmp, "go.sum", "")
            p = self.check_fake(tmp, versoes={"go": (1, 22, 1)})
            self.assertEqual(exame(p, "ferramentas", "go")["status"], "ok")
            self.assertEqual(exame(p, "reprodutibilidade", "Go")["status"], "ok")

    def test_infere_java_do_pom(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "pom.xml",
                     "<project><properties><java.version>17</java.version>"
                     "</properties></project>")
            p = self.check_fake(tmp, versoes={"java": (17, 0, 9)})
            self.assertEqual(exame(p, "ferramentas", "java")["esperado"], ">= 17")
            self.assertEqual(exame(p, "reprodutibilidade", "Java (Maven)")["status"], "info")

    def test_java_1_8_vira_8(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "pom.xml",
                     "<project><properties><java.version>1.8</java.version>"
                     "</properties></project>")
            p = self.check_fake(tmp, versoes={"java": (8, 0, 402)})
            self.assertEqual(exame(p, "ferramentas", "java")["status"], "ok")

    def test_config_declarada_sobrepoe_inferencia(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "package.json", json.dumps({"engines": {"node": ">=18"}}))
            escrever(tmp, ".ara409.json", json.dumps(
                {"ferramentas": [{"nome": "node", "minimo": "20"}]}))
            p = self.check_fake(tmp, versoes={"node": (19, 0, 0)})
            self.assertEqual(exame(p, "ferramentas", "node")["status"], "erro")

    def test_config_invalida(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, ".ara409.json", "{não é json")
            with self.assertRaises(ValueError):
                self.check_fake(tmp)

    def test_config_porta_invalida(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, ".ara409.json", json.dumps({"portas": [70000]}))
            with self.assertRaises(ValueError):
                self.check_fake(tmp)

    def test_portas_declaradas_e_compose(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, ".ara409.json", json.dumps({"portas": [3000]}))
            escrever(tmp, "docker-compose.yml",
                     'services:\n  db:\n    ports:\n      - "5432:5432"\n')
            p = self.check_fake(tmp, portas_ocupadas={5432})
            self.assertEqual(exame(p, "portas", "porta 3000")["status"], "ok")
            self.assertEqual(exame(p, "portas", "porta 5432")["status"], "atencao")

    def test_variaveis_presenca_sem_valores(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, ".env.example", "DATABASE_URL=\nAPI_KEY=\nVAZIA=\n")
            ambiente = {"DATABASE_URL": "postgres://segredo", "VAZIA": ""}
            p = self.check_fake(tmp, ambiente=ambiente)
            self.assertEqual(exame(p, "variaveis", "DATABASE_URL")["status"], "ok")
            self.assertEqual(exame(p, "variaveis", "API_KEY")["status"], "erro")
            self.assertEqual(exame(p, "variaveis", "VAZIA")["status"], "atencao")
            self.assertNotIn("segredo", json.dumps(p, ensure_ascii=False))
            self.assertNotIn("segredo", ara409.relatorio_texto(p))

    def test_arquivos_de_setup(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "README.md", "# x")
            escrever(tmp, "Makefile", "run:\n\techo oi\n")
            p = self.check_fake(tmp)
            self.assertEqual(exame(p, "arquivos", "README")["status"], "ok")
            self.assertEqual(exame(p, "arquivos", "Makefile")["status"], "ok")
            self.assertEqual(exame(p, "arquivos", "lockfile")["status"], "erro")
            self.assertEqual(exame(p, "arquivos", "LICENSE")["status"], "atencao")

    def test_lock_sem_manifesto_e_falha(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "package-lock.json", "{}")
            p = self.check_fake(tmp)
            e = exame(p, "reprodutibilidade", "Node")
            self.assertEqual(e["status"], "erro")
            self.assertIn("sem package.json", e["observado"])

    def test_manifesto_sem_lock_e_atencao(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "Cargo.toml", '[package]\nname = "x"\n')
            p = self.check_fake(tmp, versoes={"rustc": (1, 76, 0)})
            self.assertEqual(exame(p, "reprodutibilidade", "Rust")["status"], "atencao")

    def test_requirements_sem_pin(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "requirements.txt", "flask==3.0.3\nrequests>=2.32\n# nota\n")
            p = self.check_fake(tmp, versoes={"python3": (3, 12, 0)})
            e = exame(p, "reprodutibilidade", "requirements.txt")
            self.assertEqual(e["status"], "atencao")
            self.assertIn("1 de 2", e["observado"])

    def test_requirements_todo_fixado(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "requirements.txt", "flask==3.0.3\nrequests==2.32.3\n")
            p = self.check_fake(tmp, versoes={"python3": (3, 12, 0)})
            self.assertEqual(
                exame(p, "reprodutibilidade", "requirements.txt")["status"], "ok")

    def test_package_json_dependencia_frouxa(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "package.json",
                     json.dumps({"dependencies": {"a": "*", "b": "1.0.0"}}))
            escrever(tmp, "package-lock.json", "{}")
            p = self.check_fake(tmp, versoes={"node": (20, 0, 0)})
            self.assertEqual(
                exame(p, "reprodutibilidade", "package.json (versões)")["status"],
                "atencao")

    def test_pasta_vazia_gera_infos(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            p = self.check_fake(tmp)
            self.assertEqual(exame(p, "ferramentas", "ferramentas esperadas")["status"], "info")
            self.assertEqual(exame(p, "portas", "portas esperadas")["status"], "info")
            self.assertEqual(exame(p, "variaveis", "variáveis esperadas")["status"], "info")
            self.assertGreater(p["resumo"]["erro"], 0)  # README/Makefile/lockfile

    def test_projeto_saudavel(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "README.md", "# x")
            escrever(tmp, "Makefile", "run:\n\techo oi\n")
            escrever(tmp, ".gitignore", ".env\n")
            escrever(tmp, "LICENSE", "MIT")
            escrever(tmp, "package.json",
                     json.dumps({"engines": {"node": ">=20"}}))
            escrever(tmp, "package-lock.json", "{}")
            escrever(tmp, ".env.example", "PORT=\n")
            escrever(tmp, ".ara409.json", json.dumps({"portas": [3000]}))
            p = self.check_fake(tmp, ambiente={"PORT": "3000"},
                                versoes={"node": (20, 11, 0)})
            self.assertEqual(p["resumo"]["nota"], 100.0)
            self.assertEqual(p["resumo"]["diagnostico"], "saudável")
            self.assertEqual(p["prescricao"], [])


class TestPortaReal(unittest.TestCase):
    def test_porta_ocupada_e_livre(self):
        with socket.socket() as servidor:
            servidor.bind(("127.0.0.1", 0))
            servidor.listen(1)
            porta = servidor.getsockname()[1]
            self.assertTrue(ara409.porta_ocupada_real(porta))
        self.assertFalse(ara409.porta_ocupada_real(porta))


class TestGrafico(unittest.TestCase):
    def test_svg_deterministico_e_com_notas(self):
        svg = ara409.grafico_svg()
        self.assertEqual(svg, ara409.grafico_svg())
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn('width="820"', svg)
        self.assertIn("75/100", svg)
        for rotulo in ("Ferramentas", "Portas", "Variáveis de ambiente",
                       "Arquivos de setup", "Reprodutibilidade"):
            self.assertIn(rotulo, svg)


class TestCLI(unittest.TestCase):
    def rodar(self, *args):
        import contextlib
        import io
        saida, erro = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
            codigo = ara409.main(list(args))
        return codigo, saida.getvalue(), erro.getvalue()

    def test_demo(self):
        codigo, saida, _ = self.rodar("demo")
        self.assertEqual(codigo, 0)
        self.assertIn("loja-exemplo", saida)

    def test_demo_json(self):
        codigo, saida, _ = self.rodar("demo", "--json")
        self.assertEqual(codigo, 0)
        self.assertEqual(json.loads(saida)["resumo"]["nota"], 75.0)

    def test_help_e_versao(self):
        self.assertEqual(self.rodar("help")[0], 0)
        codigo, saida, _ = self.rodar("--version")
        self.assertEqual((codigo, saida.strip()), (0, "ara409 1.0.0"))

    def test_comando_desconhecido(self):
        self.assertEqual(self.rodar("explodir")[0], 2)

    def test_check_pasta_inexistente(self):
        self.assertEqual(self.rodar("check", "/tmp/ara409-nao-existe-409")[0], 2)

    def test_check_com_falha_retorna_1(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            codigo, saida, _ = self.rodar("check", tmp)
            self.assertEqual(codigo, 1)
            self.assertIn("PRONTUÁRIO", saida)

    def test_grafico(self):
        codigo, saida, _ = self.rodar("grafico")
        self.assertEqual(codigo, 0)
        self.assertTrue(saida.startswith("<svg"))


class TestWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.servidor = ara409.criar_servidor(0)
        cls.porta = cls.servidor.server_address[1]
        cls.thread = threading.Thread(target=cls.servidor.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()
        cls.servidor.server_close()

    def pedir(self, metodo, caminho, corpo=None):
        conexao = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=5)
        cabecalhos = {"Content-Type": "application/json"} if corpo is not None else {}
        conexao.request(metodo, caminho, body=corpo, headers=cabecalhos)
        resposta = conexao.getresponse()
        dados = resposta.read().decode("utf-8")
        conexao.close()
        return resposta.status, dados

    def test_pagina_prontuario(self):
        codigo, corpo = self.pedir("GET", "/")
        self.assertEqual(codigo, 200)
        self.assertIn("ficha nº 409", corpo)
        self.assertIn("O ambiente, em exame.", corpo)
        self.assertIn("carimbo", corpo)

    def test_api_demo(self):
        codigo, corpo = self.pedir("GET", "/api/demo")
        self.assertEqual(codigo, 200)
        self.assertEqual(json.loads(corpo)["resumo"]["nota"], 75.0)

    def test_api_saude(self):
        codigo, corpo = self.pedir("GET", "/api/saude")
        self.assertEqual(codigo, 200)
        dados = json.loads(corpo)
        self.assertTrue(dados["ok"])
        self.assertEqual(dados["porta"], 4090)

    def test_api_check_get_sem_pasta_400(self):
        self.assertEqual(self.pedir("GET", "/api/check")[0], 400)

    def test_api_check_pasta_inexistente_400(self):
        codigo, _ = self.pedir("GET", "/api/check?pasta=/tmp/ara409-nao-existe-409")
        self.assertEqual(codigo, 400)

    def test_api_check_post_exemplo(self):
        codigo, corpo = self.pedir("POST", "/api/check", json.dumps({"exemplo": True}))
        self.assertEqual(codigo, 200)
        self.assertEqual(json.loads(corpo)["projeto"], "loja-exemplo")

    def test_api_check_post_pasta_real(self):
        with tempfile.TemporaryDirectory(prefix="ara409-") as tmp:
            escrever(tmp, "README.md", "# x")
            codigo, corpo = self.pedir(
                "POST", "/api/check", json.dumps({"pasta": tmp}))
            self.assertEqual(codigo, 200)
            self.assertEqual(json.loads(corpo)["origem"], "pasta local")

    def test_api_check_json_invalido_400(self):
        self.assertEqual(self.pedir("POST", "/api/check", "{oops")[0], 400)

    def test_rota_desconhecida_404(self):
        self.assertEqual(self.pedir("GET", "/api/nada")[0], 404)
        self.assertEqual(self.pedir("POST", "/api/nada", "{}")[0], 404)

    def test_metodo_nao_permitido_405(self):
        self.assertEqual(self.pedir("PUT", "/api/demo", "{}")[0], 405)
        self.assertEqual(self.pedir("DELETE", "/api/check")[0], 405)
        self.assertEqual(self.pedir("POST", "/api/demo", "{}")[0], 405)

    def test_grafico_svg(self):
        codigo, corpo = self.pedir("GET", "/api/grafico.svg")
        self.assertEqual(codigo, 200)
        self.assertTrue(corpo.startswith("<svg"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
