# Fontes do PDF do dossiê

O PDF do dossiê de verificação (`scripts/dossie_pdf.py`) embute a fonte **DejaVu 2.37**, de licença livre (a de Bitstream Vera com domínio público
nas mudanças do DejaVu; texto em `LICENSE-DejaVu.txt`, autores em `AUTHORS-DejaVu.txt`). Num dossiê a citação tem de ser literal: as fontes padrão
de um PDF só têm o Latin-1, e o que ficasse fora delas viraria `?`. A DejaVu cobre o latino estendido, o grego e o cirílico, entre outros.

- Origem: <https://github.com/dejavu-fonts/dejavu-fonts/releases/tag/version_2_37> (`dejavu-fonts-ttf-2.37.tar.bz2`).
- Arquivos usados: `DejaVuSans` (texto), `DejaVuSans-Bold` (títulos), `DejaVuSans-Oblique` (citações), `DejaVuSans-BoldOblique` (negrito e itálico
  juntos) e `DejaVuSansMono` (hashes).
- Só se desenha o que, copiado do PDF, volta igual ao que se lê (o mapa ToUnicode do reportlab erra fora do plano básico, como no emoji): latim, grego e cirílico (U+0020 a U+04FF) e de U+1E00 a U+23FF (latim estendido adicional, grego estendido, pontuação, moedas, setas, matemática). O resto (emoji, ideogramas, outros alfabetos) sai como `‹U+XXXX›`, nunca como `?`, e a capa do PDF avisa; o JSON do dossiê traz o texto literal. Um teste confere o ida e volta de cada caractere desenhado, nas três fontes.

Hashes (SHA-256):

```
7da195a74c55bef988d0d48f9508bd5d849425c1770dba5d7bfc6ce9ed848954  DejaVuSans.ttf
e6476c1b80502924294eed40894c5b18e06c181444ca953e5334262df9c27724  DejaVuSans-Bold.ttf
4af75fa16ee6d3ad43e1ecec41862c24954af26a55c6bb1ebb27bd486a50f5f4  DejaVuSans-Oblique.ttf
eb436dca0c2594b73d8b603b892e374fdfd8d885d25ffb4f18df4c4c0b49e50f  DejaVuSans-BoldOblique.ttf
b4a6c3e4faab8773f4ff761d56451646409f29abedd68f05d38c2df667d3c582  DejaVuSansMono.ttf
```
