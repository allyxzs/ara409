# Changelog

## Redesenho da interface — 2026-12-14

- A interface web vira um objeto próprio: **prancheta de clínica
  antiga** na parede de azulejos verde-hospitalar, com clipe metálico
  (alça, placa, rebites e furo) prendendo a folha pautada do
  prontuário. Saem os cartões e tabelas genéricos.
- Cada exame ganha uma **caixinha marcada à mão** (✓ ok, ! atenção,
  ✗ falha, i informação), a nota geral aparece num **termômetro
  vertical** com escala 0–100 e as prescrições vão para um **bloco de
  receita destacável** (Rx, pautas azuis, assinatura e carimbo).
  Tira de admissão para informar a pasta; campos do paciente
  preenchidos à caneta.
- `assets/demo.gif` e `assets/print.png` regenerados (820×460) com a
  prancheta, as caixinhas aparecendo uma a uma, o termômetro subindo
  até 75/100 e a receita no fim; `assets/grafico.svg` redesenhado na
  mesma identidade (notas como termômetros horizontais, conferido
  byte a byte) e `assets/logo.svg` atualizado.
- Núcleo, CLI (`check`), API JSON, valores e testes preservados —
  mudou só a apresentação.

## 1.0.0 — 2026-12-14

- Primeira versão do ARA 409 — Ambiente, o doctor do ambiente de
  desenvolvimento da família 4xx (ferramentas locais e privadas).
- Exame de pasta de projeto: ferramentas esperadas (declaradas em
  `.ara409.json` ou inferidas de `package.json`, `pyproject.toml`,
  `go.mod`, `pom.xml`, `Cargo.toml` e outros manifestos) com versão
  instalada × mínima, portas ocupadas por connect local, variáveis de
  `.env.example` só pela presença (valores nunca lidos), arquivos de
  setup e reprodutibilidade (manifesto × lockfile, pins).
- CLI `bin/ara409` (`demo`, `check`, `serve`, `grafico`, `help`) e
  prontuário web em `127.0.0.1:4090` com carimbos OK/atenção/falha e
  API JSON (200/400/404/405).
- Demo determinística do exemplo embutido `loja-exemplo`
  (nota 75/100), gráfico SVG gerado, 59 testes `unittest`.
