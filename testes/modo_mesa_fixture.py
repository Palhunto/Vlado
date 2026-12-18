"""Liga o modo mesa numa raiz de teste: copia o prompts/MESA.md do projeto e regrava o manifesto de prompts.

As fixtures que montam prompts sintéticos (test_codex_integracao.CodexIntegrationTest.montar) não têm MESA.md,
então as rodadas delas congelam um manifesto sem a chave `mesa` e ficam no modo legado, como uma instalação de
antes da 1.5.0. Depois de `ligar_mesa(raiz)`, as rodadas novas congelam a chave e vão para o modo mesa.
"""
import contextlib
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

PROJETO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJETO / 'scripts'))
from comum import conferir_prompts, escrever_json, manifesto_prompts  # noqa: E402


def ligar_mesa(raiz: Path) -> None:
    shutil.copyfile(PROJETO / 'prompts' / 'MESA.md', raiz / 'prompts' / 'MESA.md')
    escrever_json(raiz / 'prompts' / 'manifesto_prompts.json', manifesto_prompts(raiz))
    conferir_prompts(raiz)


# I4 (Trilho e Sonda, 04/12): a réplica da 1.5.0, a da integração de antes do item 13 (5a1b178), que congela no modo mesa sem a camada d.
LINHAS_DA_1_6_0 = ('- O resultado de cada consulta chega entre `<<<DADOS',
                   '- Esta rodada tem um marcador, dado no fim destas instruções.',
                   '- A 1.6.0 (item 13, travas da conversa, camada d)')
# A prevenção das recusas (18/12): as duas linhas que a 1.7.0 acrescentou, a nota dela, e os trechos que ela trocou, (de hoje, da 1.6.0).
LINHAS_DA_1_7_0 = ('- papel: suporte é o trecho que sustenta a redação;',
                   '- Suporte sustentado ou parcial exige ao menos uma evidência do achado com papel suporte',
                   '- A 1.7.0 (prevenção das recusas')
TROCAS_DA_1_7_0 = (('"acao":"manter|corrigir|retirar|pendencia","evidencias_adicionais":[]}]}', '"acao":"manter|corrigir|retirar|pendencia"}]}'),
                   ('"suporte":"sustentado|parcial|nao_sustentado|ilegivel","motivo":"..."}. A redação nova recebe revisão própria em '
                    'correcao.suporte, um desses quatro valores (as evidências não vão ali), e o suporte',
                    '"suporte":"...","motivo":"..."}. A redação nova recebe revisão própria, e o suporte'),
                   ('em evidencias_adicionais do item do achado (nunca no primeiro nível nem em correcao), no mesmo formato',
                    'em evidencias_adicionais, no mesmo formato'),
                   ('nos trechos do achado (numeros_por_achado, nos dados, traz os de cada achado sustentado ou parcial como estão '
                    'escritos: copie a grafia; os de em_contradicao e em_contexto são de trechos que contrariam o achado ou só o '
                    'situam, não o valor dele, e a frase que os usa diz de quem são); um valor', 'nos trechos do achado; um valor'),
                   ('"resultados":[{"n":1,"classe":"relevante|irrelevante|ja_usado"}]}], com um item para cada um dos 20 primeiros '
                    'resultados que essa consulta devolveu, na ordem devolvida (todos, se forem menos), pelo n que a busca deu a '
                    'cada um, sem copiar a referência.',
                    '"resultados":[{"referencia":"...","classe":"relevante|irrelevante|ja_usado"}]}], classificando os 20 primeiros '
                    'resultados que essa consulta devolveu, na ordem devolvida (todos, se forem menos).'),
                   ('sem número. Um quantificador forte (todos, tudo, nenhum, nunca, sempre, integralmente) só entra quando a redação '
                    'do achado ou o trecho de suporte usa a mesma palavra; senão, diga o alcance como o achado diz (por exemplo, 3 de 5 '
                    'contratos). Só o quantificador', 'sem número. Só o quantificador'))


def replica_da_1_5_0() -> str:
    """O MESA.md de hoje sem as três linhas que a 1.6.0 acrescentou (as duas da camada d e a nota de manutenção) e sem o que a 1.7.0
    acrescentou e trocou (LINHAS_DA_1_7_0, TROCAS_DA_1_7_0). Os blocos que vão ao modelo são os da última 1.5.0 (5d9a52dc, conferido pelo
    Trilho em 04/12, e de novo pelo Prumo em 18/12 com a 1.7.0); só o hash muda. Se o MESA.md mudar e as linhas ou os trechos não estiverem
    lá, reprova em vez de montar outra coisa."""
    linhas = (PROJETO / 'prompts' / 'MESA.md').read_bytes().decode('utf-8').splitlines(keepends=True)
    acrescentadas = LINHAS_DA_1_6_0 + LINHAS_DA_1_7_0
    replica = [linha for linha in linhas if not linha.startswith(acrescentadas)]
    texto = ''.join(replica)
    if len(linhas) - len(replica) != len(acrescentadas) or '<<<DADOS' in texto:
        raise AssertionError('O MESA.md mudou: refaça a réplica da 1.5.0 (as linhas que a 1.6.0 e a 1.7.0 acrescentaram).')
    for hoje, antes in TROCAS_DA_1_7_0:
        if texto.count(hoje) != 1:
            raise AssertionError('O MESA.md mudou: refaça a réplica da 1.5.0 (os trechos que a 1.7.0 trocou).')
        texto = texto.replace(hoje, antes)
    return texto


@contextlib.contextmanager
def mesa_1_5_0(raiz: Path):
    """Liga a réplica da 1.5.0 numa raiz de teste: grava o prompts/MESA.md da réplica e, com comum.VERSAO_MESA = '1.5.0' durante todo o
    bloco, regrava o manifesto (versão 1.5.0) e confere os prompts. As rodadas que congelam dentro do bloco ficam no modo mesa 1.5.0, sem a
    camada d. O patch vale para o processo inteiro, e é o que precisa: o congelamento roda na thread de execução. Fora do bloco, o manifesto
    da raiz diz 1.5.0 e o código diz a versão de hoje, e nenhuma rodada nova congela ali; para passar a pasta ao MESA.md de hoje, ``ligar_mesa``."""
    import comum
    (raiz / 'prompts' / 'MESA.md').write_bytes(replica_da_1_5_0().encode('utf-8'))
    with patch.object(comum, 'VERSAO_MESA', '1.5.0'):
        escrever_json(raiz / 'prompts' / 'manifesto_prompts.json', manifesto_prompts(raiz))
        conferir_prompts(raiz)
        yield
