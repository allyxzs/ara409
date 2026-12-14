#!/usr/bin/env python3
"""Gera assets/demo.gif e assets/print.png (820x460) com Pillow.

Desenha o prontuário na prancheta: parede de azulejos verde-hospitalar,
prancheta de madeira com clipe metálico, folha pautada, caixinhas de
exame marcadas à mão (✓/✗/!) aparecendo uma a uma, o termômetro da
nota subindo e, no fim, o bloco de receita. Determinístico: mesmos
dados da demo (loja-exemplo, nota 75/100).
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parent.parent
LARGURA, ALTURA = 820, 460

AZULEJO = (169, 191, 174)
JUNTA = (196, 212, 199)
MADEIRA = (125, 98, 66)
MADEIRA_ESCURA = (93, 72, 48)
METAL = (185, 193, 197)
METAL_ESCURO = (110, 119, 125)
METAL_CLARO = (232, 236, 236)
PAPEL = (255, 254, 248)
PAUTA = (211, 226, 216)
MARGEM = (217, 154, 146)
TINTA = (35, 71, 58)
SUAVE = (87, 112, 95)
VERDE = (46, 111, 94)
OK = (37, 122, 69)
ATENCAO = (156, 95, 12)
FALHA = (178, 58, 46)
MERCURIO = (201, 58, 42)
CANETA = (39, 75, 115)
RECEITA_FUNDO = (253, 253, 244)
RECEITA_PAUTA = (188, 208, 228)

SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
SERIF_B = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
SERIF_I = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def fonte(caminho, tamanho):
    return ImageFont.truetype(caminho, tamanho)


# (exame, esperado → observado, marca, cor) — valores reais da demo
LINHAS = [
    ("python3", ">= 3.11 → 3.12.3", "ok", OK),
    ("node", ">= 20 → 18.19.0", "erro", FALHA),
    ("go", ">= 1.22 → não encontrada", "erro", FALHA),
    ("porta 5432", "livre → ocupada", "atencao", ATENCAO),
    ("API_KEY", "definida → ausente", "erro", FALHA),
    ("README + Makefile", "presentes → presentes", "ok", OK),
    ("lockfile", "presente → package-lock.json", "ok", OK),
    ("go.mod + go.sum", "manifesto + lock → sem go.sum", "atencao", ATENCAO),
]


def marca_a_mao(d, caixa, tipo, cor):
    """✓, ✗ ou ! desenhado com traços, como caneta na caixinha."""
    x, y, lado = caixa
    if tipo == "ok":
        d.line([x + 3, y + lado * 0.55, x + lado * 0.42, y + lado - 3],
               fill=cor, width=4)
        d.line([x + lado * 0.42, y + lado - 3, x + lado + 4, y - 5],
               fill=cor, width=4)
    elif tipo == "erro":
        d.line([x + 3, y + 2, x + lado - 2, y + lado - 2], fill=cor, width=4)
        d.line([x + lado - 2, y + 2, x + 3, y + lado - 2], fill=cor, width=4)
    else:  # atenção: !
        d.line([x + lado / 2, y + 2, x + lado / 2, y + lado - 7],
               fill=cor, width=4)
        d.ellipse([x + lado / 2 - 2.5, y + lado - 5,
                   x + lado / 2 + 2.5, y + lado], fill=cor)


def clipe(d):
    """Clipe metálico no topo da prancheta: alça, placa, rebites, furo."""
    cx = LARGURA // 2
    d.arc([cx - 52, 6, cx + 52, 62], start=180, end=360, fill=(143, 151, 156), width=11)
    for i, cor in enumerate((METAL_CLARO, METAL, (141, 151, 157), (201, 207, 209))):
        d.rounded_rectangle([cx - 96, 30 + i * 11, cx + 96, 42 + i * 11],
                            radius=6, fill=cor)
    d.rounded_rectangle([cx - 96, 30, cx + 96, 76], radius=9, outline=METAL_ESCURO, width=2)
    for rx in (cx - 70, cx + 70):
        d.ellipse([rx - 8, 45, rx + 8, 61], fill=(174, 182, 186),
                  outline=(100, 110, 116), width=2)
        d.ellipse([rx - 4, 48, rx + 1, 53], fill=(255, 255, 255))
    d.rounded_rectangle([cx - 20, 45, cx + 20, 62], radius=8, fill=(69, 79, 85))


def termometro(d, nota):
    """Termômetro vertical da nota, à direita da ficha."""
    x, topo, base = 668, 178, 336          # tubo
    d.text((x + 13, topo - 26), "NOTA", font=fonte(MONO_B, 12), fill=SUAVE, anchor="mm")
    for valor in (100, 75, 50, 25, 0):
        y = base - (base - topo) * valor / 100
        d.text((x - 8, y), str(valor), font=fonte(MONO, 11), fill=SUAVE, anchor="rm")
        d.line([x, y, x + 7, y], fill=SUAVE, width=1)
    d.rounded_rectangle([x, topo, x + 26, base + 14], radius=13,
                        fill=(238, 243, 238), outline=(113, 131, 122), width=3)
    altura_coluna = (base - topo) * nota / 100
    if altura_coluna > 4:
        d.rounded_rectangle([x + 6, base - altura_coluna, x + 20, base + 10],
                            radius=7, fill=MERCURIO)
    d.ellipse([x - 14, base + 2, x + 40, base + 56], fill=MERCURIO,
              outline=(113, 131, 122), width=3)
    d.ellipse([x - 4, base + 12, x + 12, base + 26], fill=(232, 138, 118))
    d.text((x + 13, base + 72), f"{nota:g}/100", font=fonte(MONO_B, 17),
           fill=TINTA, anchor="mm")


def quadro(reveladas, receita=False):
    img = Image.new("RGB", (LARGURA, ALTURA), AZULEJO)
    d = ImageDraw.Draw(img)
    for x in range(0, LARGURA, 92):
        d.line([x, 0, x, ALTURA], fill=JUNTA, width=3)
    for y in range(0, ALTURA, 92):
        d.line([0, y, LARGURA, y], fill=JUNTA, width=3)

    # prancheta e folha pautada
    d.rounded_rectangle([66, 38, LARGURA - 66, ALTURA - 16], radius=20,
                        fill=MADEIRA, outline=MADEIRA_ESCURA, width=2)
    d.rectangle([92, 74, LARGURA - 92, ALTURA - 34], fill=PAPEL,
                outline=(216, 210, 189), width=1)
    d.line([128, 74, 128, ALTURA - 34], fill=MARGEM, width=2)
    for y in range(196, ALTURA - 40, 28):
        d.line([100, y, LARGURA - 100, y], fill=PAUTA, width=1)
    clipe(d)

    # cabeçalho da ficha
    d.ellipse([144, 92, 180, 128], outline=VERDE, width=3)
    d.rectangle([158, 99, 166, 121], fill=FALHA)
    d.rectangle([151, 106, 173, 114], fill=FALHA)
    d.text((192, 90), "CLÍNICA DO AMBIENTE", font=fonte(MONO, 12), fill=SUAVE)
    d.text((192, 104), "ARA 409 — Ambiente", font=fonte(SERIF_B, 27), fill=TINTA)
    d.rectangle([592, 94, 704, 126], outline=VERDE, width=2)
    d.text((648, 110), "ficha nº 409", font=fonte(MONO, 15), fill=VERDE, anchor="mm")
    d.line([144, 140, 712, 140], fill=VERDE, width=2)
    d.line([144, 144, 712, 144], fill=VERDE, width=1)
    d.text((144, 150), "Paciente:", font=fonte(SERIF, 16), fill=SUAVE)
    d.text((222, 150), "loja-exemplo (exemplo embutido)",
           font=fonte(SERIF_I, 16), fill=CANETA)

    # caixinhas de exame marcadas à mão
    y = 180
    for i, (exame, detalhe, tipo, cor) in enumerate(LINHAS):
        if i >= reveladas:
            break
        d.rectangle([146, y, 168, y + 22], fill=(255, 255, 255),
                    outline=(77, 106, 92), width=2)
        marca_a_mao(d, (146, y, 22), tipo, cor)
        d.text((182, y + 2), exame, font=fonte(MONO_B, 15), fill=TINTA)
        d.text((384, y + 4), detalhe, font=fonte(MONO, 12), fill=SUAVE)
        y += 24

    nota = 75 * reveladas / len(LINHAS)
    termometro(d, round(nota) if reveladas < len(LINHAS) else 75)

    if receita:
        # bloco de receita destacável no pé da folha
        d.rectangle([140, 376, 620, 420], fill=RECEITA_FUNDO,
                    outline=(201, 212, 194), width=1)
        for yy in range(392, 420, 14):
            d.line([148, yy, 612, yy], fill=RECEITA_PAUTA, width=1)
        for x in range(142, 620, 12):
            d.line([x, 376, x + 6, 376], fill=(157, 179, 164), width=3)
        d.text((152, 382), "Rx", font=fonte(SERIF_I, 26), fill=VERDE)
        d.text((196, 384), "Receita: 6 prescrições — atualizar o node,",
               font=fonte(SERIF_I, 15), fill=CANETA)
        d.text((196, 402), "instalar o go, definir API_KEY…  Ass.: Dr. Ambiente",
               font=fonte(SERIF_I, 15), fill=CANETA)
    return img


def main():
    quadros = [quadro(n) for n in range(len(LINHAS) + 1)]
    final = quadro(len(LINHAS), receita=True)
    quadros += [final] * 4
    destino_gif = RAIZ / "assets" / "demo.gif"
    destino_png = RAIZ / "assets" / "print.png"
    quadros[0].save(
        destino_gif, save_all=True, append_images=quadros[1:],
        duration=420, loop=0, optimize=True,
    )
    final.save(destino_png, optimize=True)
    print(f"{destino_gif} {destino_gif.stat().st_size} bytes, {len(quadros)} quadros")
    print(f"{destino_png} {destino_png.stat().st_size} bytes")


if __name__ == "__main__":
    main()
