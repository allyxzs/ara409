#!/usr/bin/env python3
"""Gera assets/demo.gif e assets/print.png (820x460) com Pillow.

Desenha a ficha de exame da clínica do ambiente: as linhas do
prontuário do exemplo embutido aparecem uma a uma e recebem o carimbo
OK / ATENÇÃO / FALHA. Determinístico: mesmos dados da demo.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parent.parent
LARGURA, ALTURA = 820, 460

PAPEL = (233, 226, 207)
FICHA = (255, 253, 244)
TINTA = (51, 65, 58)
SUAVE = (107, 114, 99)
LINHA = (201, 191, 165)
PAUTA = (231, 223, 201)
MARGEM = (227, 183, 176)
VERDE = (46, 111, 94)
OK = (46, 125, 79)
ATENCAO = (168, 106, 18)
FALHA = (178, 58, 46)

SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
SERIF_B = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def fonte(caminho, tamanho):
    return ImageFont.truetype(caminho, tamanho)


# (exame, esperado, observado, carimbo, cor)
LINHAS = [
    ("python3", ">= 3.11", "3.12.3", "OK", OK),
    ("node", ">= 20", "18.19.0", "FALHA", FALHA),
    ("go", ">= 1.22", "não encontrada", "FALHA", FALHA),
    ("porta 5432", "livre", "ocupada", "ATENÇÃO", ATENCAO),
    ("API_KEY", "definida", "ausente", "FALHA", FALHA),
    ("README + Makefile", "presentes", "presentes", "OK", OK),
    ("lockfile", "presente", "package-lock.json", "OK", OK),
    ("go.mod + go.sum", "manifesto + lock", "sem go.sum", "ATENÇÃO", ATENCAO),
]


def carimbo(base, texto, cor, centro, angulo=-4, tamanho=15):
    fonte_c = fonte(MONO_B, tamanho)
    caixa = ImageDraw.Draw(Image.new("RGBA", (1, 1))).textbbox((0, 0), texto, font=fonte_c)
    w, h = caixa[2] - caixa[0] + 22, caixa[3] - caixa[1] + 14
    selo = Image.new("RGBA", (w + 8, h + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(selo)
    d.rounded_rectangle([4, 4, w + 3, h + 3], radius=4, outline=cor + (255,), width=3)
    d.text(((w + 8) / 2, (h + 8) / 2), texto, font=fonte_c, fill=cor + (255,),
           anchor="mm")
    selo = selo.rotate(angulo, expand=True, resample=Image.BICUBIC)
    base.alpha_composite(selo, (int(centro[0] - selo.width / 2),
                                int(centro[1] - selo.height / 2)))


def quadro(reveladas, nota_final=False):
    img = Image.new("RGBA", (LARGURA, ALTURA), PAPEL + (255,))
    d = ImageDraw.Draw(img)
    d.rectangle([26, 18, LARGURA - 26, ALTURA - 18], fill=FICHA, outline=LINHA, width=2)
    d.line([86, 18, 86, ALTURA - 18], fill=MARGEM, width=2)
    for y in range(150, ALTURA - 30, 33):
        d.line([40, y, LARGURA - 40, y], fill=PAUTA, width=1)

    d.text((108, 38), "CLÍNICA DO AMBIENTE · DEV LOCAL E PRIVADO",
           font=fonte(MONO, 13), fill=SUAVE)
    d.text((108, 58), "ARA 409 — Ambiente", font=fonte(SERIF_B, 32), fill=TINTA)
    d.text((108, 98), "O ambiente, em exame.", font=fonte(SERIF, 17), fill=SUAVE)
    d.rectangle([648, 40, 772, 76], outline=VERDE, width=2)
    d.text((710, 58), "ficha nº 409", font=fonte(MONO, 16), fill=VERDE, anchor="mm")
    d.line([108, 128, 772, 128], fill=VERDE, width=2)
    d.text((108, 134), "Paciente: loja-exemplo (exemplo embutido)",
           font=fonte(SERIF, 16), fill=TINTA)

    y = 182
    d.text((108, y - 24), "EXAME", font=fonte(MONO_B, 12), fill=SUAVE)
    d.text((330, y - 24), "ESPERADO", font=fonte(MONO_B, 12), fill=SUAVE)
    d.text((480, y - 24), "OBSERVADO", font=fonte(MONO_B, 12), fill=SUAVE)
    d.text((680, y - 24), "CARIMBO", font=fonte(MONO_B, 12), fill=SUAVE)
    for i, (exame, esperado, observado, selo, cor) in enumerate(LINHAS):
        if i >= reveladas:
            break
        d.text((108, y), exame, font=fonte(MONO, 16), fill=TINTA)
        d.text((330, y), esperado, font=fonte(SERIF, 16), fill=TINTA)
        d.text((480, y), observado, font=fonte(MONO, 15), fill=TINTA)
        carimbo(img, selo, cor, (706, y + 10))
        y += 29

    if nota_final:
        d.text((108, ALTURA - 40),
               "Diagnóstico: precisa de tratamento · 12 ok · 3 atenção · 3 falha",
               font=fonte(SERIF, 16), fill=TINTA)
        carimbo(img, "NOTA 75/100", FALHA, (706, ALTURA - 34), angulo=-6, tamanho=17)
    return img.convert("RGB")


def main():
    quadros = [quadro(n) for n in range(len(LINHAS) + 1)]
    final = quadro(len(LINHAS), nota_final=True)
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
