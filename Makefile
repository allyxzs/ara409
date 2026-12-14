.PHONY: demo check serve test grafico assets

demo:
	./bin/ara409 demo

check:
	./bin/ara409 check .

serve:
	./bin/ara409 serve

test:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v

grafico:
	./bin/ara409 grafico > assets/grafico.svg

assets:
	python3 tools/gerar_assets.py
