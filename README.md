# ARA 409 — Ambiente

![logo](assets/logo.svg)

**O ambiente, em exame.**

![demo](assets/demo.gif)

O ARA 409 é o **doctor do ambiente de desenvolvimento** da família 4xx:
ele examina a pasta de um projeto na sua própria máquina e entrega um
prontuário — ferramentas esperadas com versão instalada × mínima,
portas ocupadas, variáveis de ambiente presentes ou ausentes, arquivos
de setup e reprodutibilidade — cada exame com sua caixinha marcada à
mão (**✓** ok, **!** atenção, **✗** falha), a nota geral no termômetro
e uma receita com a prescrição do que corrigir. Tudo local e privado: Python 3.12 só com a biblioteca
padrão, sem rede externa, servidor apenas em `127.0.0.1:4090`.

![print](assets/print.png)

![gráfico](assets/grafico.svg)

## O exame

| Categoria | O que é conferido |
|---|---|
| Ferramentas | Versão instalada (rodando `<comando> --version` localmente) × versão mínima esperada |
| Portas | Se algo já escuta na porta esperada (connect TCP em `127.0.0.1`) |
| Variáveis de ambiente | Presença/ausência (e vazia) das variáveis de `.env.example` — **valores nunca são lidos** |
| Arquivos de setup | README, Makefile, `.gitignore`, LICENSE, lockfile, `.env.example` e arquivos declarados |
| Reprodutibilidade | Manifesto × lockfile (`package.json`/`package-lock.json`, `go.mod`/`go.sum`, `Cargo.toml`/`Cargo.lock`…), lockfile órfão sem manifesto, `requirements.txt` sem `==`, dependência em `*`/`latest` |

De onde vêm as expectativas, nesta ordem de prioridade:

1. **Declaradas** em `.ara409.json` na raiz do projeto (sobrescrevem a inferência):

   ```json
   {
     "ferramentas": [{"nome": "python3", "minimo": "3.11"},
                     {"nome": "node", "minimo": "20"}],
     "portas": [3000, 5432],
     "variaveis": ["DATABASE_URL", "API_KEY"],
     "arquivos": ["README.md", "Makefile"]
   }
   ```

2. **Inferidas dos manifestos**: `engines` do `package.json` e `.nvmrc`
   (node/npm), `requires-python` do `pyproject.toml` e `.python-version`
   (python3), diretiva `go` do `go.mod`, `java.version` do `pom.xml` /
   `build.gradle`, `rust-version` do `Cargo.toml`, `ruby` do `Gemfile`,
   `require.php` do `composer.json`, `.tool-versions`, e portas do
   `docker-compose.yml`.

A nota é `100 × (ok + 0,5 × atenção) / exames avaliados` (exames
`info` não pesam). Diagnóstico: **saudável**, **atenção recomendada**
ou **precisa de tratamento**.

## Valores reais (demo determinística)

A `demo` usa um retrato embutido do projeto fictício `loja-exemplo` e
passa pelo mesmo avaliador da checagem real — por isso o resultado não
depende da máquina:

```text
$ ./bin/ara409 demo
PRONTUÁRIO Nº 409 — CLÍNICA DO AMBIENTE
Paciente: loja-exemplo  (exemplo embutido)
Diagnóstico: precisa de tratamento — nota 75/100 (12 ok, 3 atenção, 3 falha, 0 info)

Ferramentas (nota 50)
  [OK]      python3: esperado >= 3.11; observado 3.12.3
  [FALHA]   node: esperado >= 20; observado 18.19.0
  [FALHA]   go: esperado >= 1.22; observado não encontrada
  [OK]      git: esperado >= 2.40; observado 2.43.0

Portas (nota 75)
  [OK]      porta 3000: esperado livre; observado livre
  [ATENÇÃO] porta 5432: esperado livre; observado ocupada
...
```

Notas por categoria do exemplo: Ferramentas **50**, Portas **75**,
Variáveis de ambiente **66,7**, Arquivos de setup **100**,
Reprodutibilidade **66,7** — nota geral **75/100**, com 6 itens na
prescrição. O mesmo projeto existe em `examples/projeto-exemplo/` para
a checagem real (o resultado aí depende da sua máquina).

## Como rodar

Requer Python 3.12+ (só biblioteca padrão; Pillow apenas para
regenerar os assets de imagem).

```sh
chmod +x bin/ara409
./bin/ara409 demo                       # prontuário do exemplo embutido
./bin/ara409 demo --json                # o mesmo, em JSON
./bin/ara409 check .                    # examina a pasta atual
./bin/ara409 check ~/meu-projeto --json # examina outra pasta, em JSON
./bin/ara409 serve                      # prontuário web: http://127.0.0.1:4090
./bin/ara409 grafico > assets/grafico.svg
./bin/ara409 help
make test                               # 59 testes
```

Códigos de saída do `check`: `0` saudável ou só atenção, `1` há pelo
menos uma falha, `2` uso inválido ou pasta/`.ara409.json` inválido —
dá para usar como porteiro num script de setup ou hook.

Na web, o prontuário abre como uma **prancheta de clínica antiga**
pendurada na parede de azulejos verde-hospitalar: clipe metálico no
topo prendendo a folha pautada, ficha de exame com caixinhas marcadas
à mão (✓/!/✗), termômetro vertical com a nota, bloco de receita
destacável (Rx) com as prescrições e carimbo da clínica. Abre com o
exemplo embutido; informe o caminho de uma pasta na tira de admissão
para examinar o projeto de verdade.

## API JSON

| Rota | Método | Resposta |
|---|---|---|
| `/` | GET | prontuário web (HTML) |
| `/api/demo` | GET | prontuário do exemplo embutido |
| `/api/check?pasta=/caminho` | GET | prontuário da pasta |
| `/api/check` | POST `{"pasta": "/caminho"}` ou `{"exemplo": true}` | prontuário |
| `/api/saude` | GET | `{"ok": true, "servico": "ara409", "versao": "1.0.0", "porta": 4090}` |
| `/api/grafico.svg` | GET | gráfico SVG das notas do exemplo |

Erros em JSON (`{"erro": "..."}`): **400** para pasta ausente/
inexistente, JSON inválido ou `.ara409.json` inválido; **404** para
rota desconhecida; **405** para método não permitido.

## Privacidade

- Nada sai da máquina: o servidor escuta só em `127.0.0.1:4090`, a
  checagem de portas é um connect local e não há nenhuma chamada de
  rede externa, telemetria ou conta.
- Variáveis de ambiente são conferidas **só pela presença**: o valor
  nunca é lido para o relatório, exibido, logado ou enviado. Do
  `.env.example` só os nomes são extraídos; o arquivo `.env` nem é
  aberto.
- As únicas execuções são `<ferramenta> --version` das ferramentas
  esperadas, com timeout, para ler a versão instalada.

## Testes

59 testes `unittest` (só stdlib), cobrindo parse e comparação de
versões, intervalos (`>=`, `^`, `20.x`), aliases, chaves do
`.env.example` sem vazar valores, âncoras da demo (18 exames,
12 ok / 3 atenção / 3 falha, nota 75), inferência de node/python/go/
java, config declarada e inválida, portas de config e compose,
variáveis presente/ausente/vazia sem valores no relatório, arquivos
de setup, lockfile órfão, manifesto sem lock, pins, projeto saudável
com nota 100, porta real ocupada/livre, gráfico determinístico, CLI
(códigos de saída) e API web (200/400/404/405) num servidor efêmero.

```sh
make test
```

## Estrutura

```text
bin/ara409                    lançador (CLI)
src/ara409.py                 núcleo: coleta, exame, relatório, gráfico, web, CLI
tests/test_ara409.py          59 testes unittest
examples/projeto-exemplo/     projeto fictício para o check real
assets/logo.svg               logo (prancheta, clipe metálico, caixinhas e termômetro)
assets/demo.gif               demo animada 820×460
assets/print.png              print da prancheta 820×460
assets/grafico.svg            notas por categoria na prancheta, em termômetros (gerado por `ara409 grafico`)
tools/gerar_assets.py         gera demo.gif/print.png com Pillow
Makefile                      demo, check, serve, test, grafico, assets
.github/workflows/ci.yml      CI ubuntu-24.04: testes + gráfico byte a byte
```

## Limitações

- A inferência olha só a **raiz** da pasta (sem recursão em
  monorepos) e os manifestos listados acima; ecossistemas sem
  lockfile padrão (Maven) entram como `info`.
- Porta ocupada é **atenção**, não falha: pode ser o próprio serviço
  do projeto já rodando — quem decide é você.
- Versões são comparadas numericamente por componentes; pré-lançamentos
  (`-rc1`, `+build`) são ignorados no parse.
- O exame não instala nem corrige nada: diagnostica e prescreve, a
  mão que trata é a sua.

## Licença

MIT — Copyright (c) 2026 allyxzs. Veja [LICENSE](LICENSE).
