"""A versão de entrega do dossiê (D5; R-DOS-7).

A versão interna é a da redação: tem tudo, inclusive o pedido de ajuste aberto e a imagem do original. A **entrega** vai a quem não é da redação, para
um destinatário dito antes. Ela sai do mesmo modelo, com o que muda aqui:

* só se gera com a publicação registrada, ao menos uma afirmação e nenhuma publicada sem suporte e sem justificativa (``bloqueio``);
* sem o que é só da redação: o pedido de ajuste aberto e as observações da revisão;
* sem imagem do original (o recorte mostra a página inteira, com o que há nela fora do trecho) e sem os arquivos originais, a menos que o editor
  mande incluí-los (as tarjas não alcançam o que está dentro de um arquivo);
* **fonte protegida**: o original nunca vai em pacote nenhum; na entrega, também sem o hash, o órgão e a data de recebimento do documento, a menos
  que o editor marque o hash afirmação por afirmação;
* as tarjas de ``dossie_tarjas`` sobre todo o texto, e o anexo E que as conta.

Sem modelo e sem rede. Nada aqui lê arquivo: recebe o modelo de ``dossie.montar``.
"""
from __future__ import annotations

from copy import deepcopy

import dossie_tarjas

ORIGEM_DO_PROTEGIDO = {'tipo': 'fonte_protegida', 'rotulo': 'Fonte protegida'}  # o que a entrega diz da origem de um documento protegido: nada mais
DECLARACAO_DAS_TARJAS = ('Esta versão foi tarjada para entrega (anexo E): saem sozinhos só CPF, telefone, e-mail e endereço com CEP; qualquer outro dado '
                         'pessoal só foi tarjado se o editor o marcou. As tarjas valem para o texto deste dossiê, não para dentro dos arquivos originais.')
DECLARACAO_SEM_IMAGEM = ('Páginas marcadas como OCR foram lidas por reconhecimento automático, sujeito a erro. Esta versão não traz a imagem do original: '
                         'o trecho citado está no texto e a página está no localizador.')
DECLARACAO_SEM_ORIGINAIS = ('Os arquivos originais não acompanham esta versão. Para conferir um documento, calcule o SHA-256 do arquivo que você '
                            'recebeu e compare com o hash listado.')


def bloqueios(modelo: dict) -> list[str]:
    """Os motivos de não liberar a entrega (vazio se está liberada), na mesma regra do ``dossie-resumo``."""
    motivos = []
    if modelo['cabecalho']['publicacao'] is None:
        motivos.append('Registre a publicação para gerar a versão de entrega.')
    if not modelo['afirmacoes']:
        motivos.append('O texto ainda não tem afirmações a conferir.')
    sem = [a['identificador'] for a in modelo['afirmacoes'] if a['bloqueia_a_entrega']]
    if sem:
        motivos.append('Há afirmação publicada sem suporte documental e sem justificativa: ' + ', '.join(sem) +
                       '. O editor justifica cada uma (ou a conferência encontra o suporte) antes da entrega.')
    return motivos


def _protegida(e: dict) -> bool:
    return bool(e.get('disponivel') and e['documento']['rotulo'])


def preparar(modelo: dict, decisoes: list[dict], hash_de_fonte_protegida=(), incluir_originais=False) -> dict:
    """O modelo da versão de entrega, já tarjado (o de entrada não muda). ``hash_de_fonte_protegida``: os identificadores das afirmações em
    que o editor marcou o hash do documento de fonte protegida."""
    saida = deepcopy(modelo)
    saida['versao'] = 'entrega'
    liberados = set(hash_de_fonte_protegida)
    documentos_com_hash = set()
    for a in saida['afirmacoes']:
        a['pedido_de_ajuste_aberto'] = None
        a['quem_decidiu']['observacao'] = None
        for e in a['evidencias']:
            if not _protegida(e):
                continue
            e['documento']['orgao_emissor'] = None
            e['documento']['natureza_do_documento'] = None
            e['recebido_no_vlado'] = None
            e['captura_web'] = None
            e['origem_do_documento'] = ORIGEM_DO_PROTEGIDO  # quem registrou a origem, quando e o hash do registro levariam à fonte
            if a['identificador'] in liberados:
                documentos_com_hash.add(e['documento_id'])
            else:
                e['hash_do_original'] = e['hash_do_derivado'] = None
    for d in saida['anexos']['documentos']:
        if d['rotulo']:
            d['orgao'] = None
            d['natureza'] = None
            d['origem'] = ORIGEM_DO_PROTEGIDO
            d['recebido_no_vlado'] = None
            if d['documento_id'] not in documentos_com_hash:
                d['hash_do_original'] = d['hash_do_derivado'] = None
    saida['pacote'] = {'arquivos': [], 'nao_incluidos': [], 'recortes': [], 'originais_incluidos': bool(incluir_originais)}
    saida, anexo_e = dossie_tarjas.aplicar(saida, decisoes)
    saida['anexos']['tarjas'] = anexo_e
    declaracoes = []
    for d in saida['declaracoes_fixas']:
        declaracoes.append({**d, 'texto': DECLARACAO_SEM_IMAGEM} if d['codigo'] == 'ocr' else d)
    declaracoes.append({'codigo': 'tarjas', 'texto': DECLARACAO_DAS_TARJAS})
    if not incluir_originais:
        declaracoes.append({'codigo': 'sem_originais', 'texto': DECLARACAO_SEM_ORIGINAIS})
    saida['declaracoes_fixas'] = declaracoes
    return saida


def afirmacoes_com_fonte_protegida(modelo: dict) -> set[str]:
    """Os identificadores das afirmações que citam documento de fonte protegida (as únicas em que o editor pode marcar o hash)."""
    return {a['identificador'] for a in modelo['afirmacoes'] if any(_protegida(e) for e in a['evidencias'])}
