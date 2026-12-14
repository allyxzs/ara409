# Changelog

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
