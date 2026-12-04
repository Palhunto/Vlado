"""Gera as respostas REAIS das rotas do dossiê (servidor do Prumo, D1 a D5) como fixtures sintéticas para os testes da tela (testes/fixtures/dossie/*.json).

Uso, na raiz do projeto: ``python testes/gerar_fixtures_dossie.py``. Dados fictícios; "agora" fixo em 29/11/2026, 15h00 UTC. Rodar de novo quando o servidor do dossiê
mudar o formato. As mesmas funções que o servidor chama; o que a rede acrescenta (sessão, papel) não entra aqui.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch
import uuid

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
sys.path.insert(0, str(RAIZ / 'testes'))
import caderno
import diligencias
import dossie
import dossies
import ocr_conferido
import origens
import rotas_dossie
from test_dossie import Base, CONTA, QUANDO, TEXTO

SAIDA = RAIZ / 'testes' / 'fixtures' / 'dossie'
AGORA = datetime(2026, 11, 29, 15, 0, 0, tzinfo=timezone.utc)
FONE = '(11) 98765-4321'


def fixar_o_tempo(valor):
    """A hora que o servidor anotou (com microssegundos) vira o "agora" fixo: a fixture não muda a cada geração, e a tela é testada com a mesma hora."""
    if isinstance(valor, dict):
        return {k: fixar_o_tempo(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [fixar_o_tempo(v) for v in valor]
    if isinstance(valor, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+\+00:00', valor):
        return AGORA.isoformat()
    return valor


def gravar(nome, dados):
    dados = fixar_o_tempo(dados)
    SAIDA.mkdir(parents=True, exist_ok=True)
    (SAIDA / f'{nome}.json').write_text(json.dumps(dados, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')


class Gerar(Base):
    def rota(self, operacao, dados=None, conta=CONTA):
        return rotas_dossie.executar(self.root, operacao, {'caso': 'alpha', **(dados or {})}, conta, None)

    def rid(self):
        return {'requisicao_id': uuid.uuid4().hex, 'autor': 'Ana Lima'}

    def interno(self):
        return dossies.gerar_interno(self.root, {'caso': 'alpha', 'texto_id': self.record['id'], **self.rid()}, CONTA, AGORA, recortador='so_o_pronto')

    def entrega(self, **extra):
        return dossies.gerar_entrega(self.root, {'caso': 'alpha', 'texto_id': self.record['id'], 'destinatario': 'Marina Costa, advogada', **self.rid(), **extra}, CONTA, AGORA)

    def recusa(self, nome, chamada):
        try:
            chamada()
        except ValueError as erro:
            gravar(nome, {'erro': str(erro)})
        else:
            raise AssertionError(f'{nome}: a recusa esperada não veio')

    def test_gerar(self):
        texto_id = self.record['id']
        gravar('resumo_antes_da_publicacao', self.rota('dossie-resumo', {'texto_id': texto_id}))
        gravar('geracoes_vazia', self.rota('dossie-geracoes', {'texto_id': texto_id}))
        self.recusa('erro_entrega_sem_publicacao', lambda: self.entrega())
        for indice in range(3):
            self.classificar(indice)
        publicada = self.rota('publicacao-registrar', {**self.rid(), 'texto_id': texto_id, 'titulo': 'A obra parada', 'veiculo': 'Jornal da Vila', 'autores': ['Rita Souza'],
                                                         'url': 'https://jornal.example/obra-parada', 'publicado_em': QUANDO, 'texto': TEXTO})
        gravar('publicacao_registrada', publicada)
        gravar('publicacao_lista', self.rota('publicacao-listar'))
        gravar('resumo_entrega_bloqueada', self.rota('dossie-resumo', {'texto_id': texto_id}))
        gravar('publicacao_corrigida', self.rota('publicacao-corrigir', {**self.rid(), 'id': publicada['id'], 'anterior_sha256': publicada['sha256'],
                                                                          'em': {'data': '2026-11-26', 'hora': '09:10', 'fuso': 'America/Sao_Paulo'},
                                                                          'o_que_mudou': 'Corrigido o ano do pagamento.', 'afirmacoes': ['AF-alpha-02']}))
        self.justificar(2)
        self.contato(('AF-alpha-01',), resposta={'forma': 'literal', 'texto': f'Respondeu pelo telefone {FONE}.', 'recebida_em': '2026-11-26'})
        gravar('resumo_liberado', self.rota('dossie-resumo', {'texto_id': texto_id}))
        gravar('gerar_interno', self.interno())
        gravar('geracoes', self.rota('dossie-geracoes', {'texto_id': texto_id}))
        gravar('tarjas', self.rota('dossie-tarjas', {'texto_id': texto_id}))
        chave = self.rota('dossie-tarjas', {'texto_id': texto_id})['automaticas'][0]['chave']
        gravar('tarja_marcar', self.rota('dossie-tarja', {**self.rid(), 'texto_id': texto_id, 'acao': 'marcar', 'termo': 'Secretário de Obras'}))
        gravar('tarja_reverter', self.rota('dossie-tarja', {**self.rid(), 'texto_id': texto_id, 'acao': 'reverter', 'chave': chave, 'motivo': 'É o telefone da assessoria, público.'}))
        gravar('tarjas_depois', self.rota('dossie-tarjas', {'texto_id': texto_id}))
        self.recusa('erro_entrega_sem_destinatario', lambda: self.entrega(destinatario=''))
        gravar('gerar_entrega', self.entrega())
        gravar('entregas', self.rota('dossie-entregas', {'texto_id': texto_id}))
        # C5: um termo que não aparece no texto (a lista diz 0 vezes e a tela avisa, em vez de «✓ Tarjada»).
        self.rota('dossie-tarja', {**self.rid(), 'texto_id': texto_id, 'acao': 'marcar', 'termo': 'Beltrano Sicrano'})
        gravar('tarjas_termo_ausente', self.rota('dossie-tarjas', {'texto_id': texto_id}))

    def test_gerar_com_fonte_protegida(self):
        texto_id = self.record['id']
        documento = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': documento['documento_id'],
                                      'documento_sha256': documento['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        for indice in range(3):
            self.classificar(indice)
        self.justificar(2)
        self.rota('publicacao-registrar', {**self.rid(), 'texto_id': texto_id, 'titulo': 'A obra parada', 'veiculo': 'Jornal da Vila', 'autores': ['Rita Souza'],
                                          'url': 'https://jornal.example/obra-parada', 'publicado_em': QUANDO, 'texto': TEXTO})
        gravar('resumo_fonte_protegida', self.rota('dossie-resumo', {'texto_id': texto_id}))
        gravar('origem_listar_protegida', self.rota('origem-listar'))
        gravar('gerar_entrega_hash_marcado', self.entrega(hash_de_fonte_protegida=['AF-alpha-01']))

    def test_gerar_publicacao_com_frase_alterada_e_frase_fora(self):
        texto_id = self.record['id']
        dados = {**self.rid(), 'texto_id': texto_id, 'titulo': 'A obra parada', 'veiculo': 'Jornal da Vila', 'autores': ['Rita Souza', 'Paulo Reis'],
                 'url': 'https://jornal.example/obra-parada', 'publicado_em': QUANDO}
        publicada = self.rota('publicacao-registrar', {**dados, 'texto': 'A fonte declara valor 12.' + chr(10) * 2 + 'O valor foi pago em 2022.'})
        gravar('publicacao_com_alteradas', publicada)
        self.recusa('erro_publicacao_repetida', lambda: self.rota('publicacao-registrar', {**dados, **self.rid(), 'texto': TEXTO}))
        corrigida = self.rota('publicacao-corrigir', {**self.rid(), 'id': publicada['id'], 'anterior_sha256': publicada['sha256'], 'em': {'data': '2026-11-26', 'hora': '09:10', 'fuso': 'America/Sao_Paulo'},
                                                       'o_que_mudou': 'Voltamos ao ano de 2021.', 'afirmacoes': ['AF-alpha-02'], 'texto': TEXTO})
        gravar('publicacao_corrigida_com_texto', corrigida)
        self.recusa('erro_publicacao_registro_mudou', lambda: self.rota('publicacao-corrigir', {**self.rid(), 'id': publicada['id'], 'anterior_sha256': publicada['sha256'],
                                                                                                'em': {'data': '2026-11-27', 'hora': '10:00', 'fuso': 'America/Sao_Paulo'}, 'o_que_mudou': 'Outra.'}))
        self.recusa('erro_publicacao_correcao_igual', lambda: self.rota('publicacao-corrigir', {**self.rid(), 'id': publicada['id'], 'anterior_sha256': corrigida['sha256'],
                                                                                                'em': {'data': '2026-11-27', 'hora': '10:00', 'fuso': 'America/Sao_Paulo'}, 'o_que_mudou': 'Igual.', 'texto': TEXTO}))

    def test_gerar_origens(self):
        documentos = caderno.documentos(self.root, 'alpha')['documentos']
        d1, d2, d3 = documentos[0], documentos[1], documentos[2]
        gravar('origem_listar_vazia', self.rota('origem-listar'))
        (self.root / 'casos/alpha/procedencia_downloads.tsv').write_text(
            'pauta' + chr(9) + 'arquivo' + chr(9) + 'url' + chr(9) + 'baixado_em_utc' + chr(9) + 'bytes' + chr(9) + 'sha256' + chr(10)
            + chr(9).join(['p', 'a.pdf', 'https://tce.example/doc/9', '2026-11-25T03:45:27Z', '10', d1['sha256']]) + chr(10), encoding='utf-8')
        gravar('origem_listar_sugestao', self.rota('origem-listar'))
        base = lambda d: {**self.rid(), 'documento_id': d['documento_id'], 'documento_sha256': d['sha256']}
        gravar('origem_download', self.rota('origem-registrar', {**base(d1), 'tipo': 'download', 'url': 'https://tce.example/doc/9',
                                                                    'baixado_em': {'data': '2026-11-25', 'hora': '00:45', 'fuso': 'America/Sao_Paulo'}}))
        gravar('origem_resposta_lai', self.rota('origem-registrar', {**base(d2), 'tipo': 'resposta_lai', 'protocolo': '00000.000123/2026-01', 'respondido_em': '2026-11-10'}))
        self.recusa('erro_origem_campo_obrigatorio', lambda: self.rota('origem-registrar', {**base(d3), 'tipo': 'download', 'url': 'https://x.example'}))
        remetente = self.rota('origem-registrar', {**base(d3), 'tipo': 'remetente_institucional', 'remetente': 'Secretaria de Obras', 'recebido_em': '2026-11-11'})
        gravar('origem_remetente', remetente)
        gravar('origem_listar_registradas', self.rota('origem-listar'))
        gravar('origem_corrigida', self.rota('origem-registrar', {**self.rid(), 'id': remetente['id'], 'anterior_sha256': remetente['sha256'], 'tipo': 'remetente_institucional',
                                                                   'remetente': 'Gabinete do Secretário'}))
        self.recusa('erro_origem_ja_registrada', lambda: self.rota('origem-registrar', {**base(d1), 'tipo': 'fonte_protegida'}))

    def test_gerar_ocr(self):
        """O corpus sintético não tem PDF: o documento ganha 3 páginas, a 2 lida por OCR (como test_ocr_conferido), e o item pendente do resumo ganha a página e o trecho."""
        trecho = 'Valor do aditivo: R$ 1.234,56 (um mil duzentos e trinta e quatro reais).'
        motor = {'motor': 'ocrmypdf', 'versoes': {'tesseract': '5.3.0', 'ocrmypdf': '16.1'}}
        original = ocr_conferido._documento

        def com_paginas(root, case, documento_id, sha):
            doc = dict(original(root, case, documento_id, sha))
            doc['paginas_pdf'] = 3
            doc['extracao_pdf'] = {'paginas_origem': {'1': 'texto_nativo', '2': 'ocr', '3': 'texto_nativo'}, 'paginas_ocr': [2], 'ocr_motor': motor}
            return doc
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        corpo = {**self.rid(), 'documento_id': doc['documento_id'], 'documento_sha256': doc['sha256'], 'pagina_pdf': 2, 'trecho': trecho}
        with patch.object(ocr_conferido, '_documento', com_paginas), patch.object(dossie, '_origem_da_pagina', lambda d, p: ('ocr', motor)):
            resumo = self.rota('dossie-resumo', {'texto_id': self.record['id']})
            for item in resumo['textos'][0]['ocr_pendentes']:
                item['pagina_pdf'], item['trecho'] = 2, trecho
            gravar('resumo_ocr_pendente', resumo)
            gravar('ocr_listar_vazia', self.rota('ocr-listar'))
            gravar('ocr_conferida', self.rota('ocr-conferir', corpo))
            gravar('ocr_listar_conferida', self.rota('ocr-listar'))
            self.recusa('erro_ocr_repetido', lambda: self.rota('ocr-conferir', {**corpo, **self.rid()}))
            local = {**self.rid(), 'documento_id': doc['documento_id'], 'documento_sha256': doc['sha256'], 'pagina_pdf': 2, 'trecho': 'Outro trecho lido por OCR na mesma página.'}
            gravar('ocr_conferida_local', self.rota('ocr-conferir', {**local, 'autor': 'Ana Lima'}, conta=None))
            self.recusa('erro_ocr_local_sem_nome', lambda: self.rota('ocr-conferir', {**local, **self.rid(), 'trecho': 'Mais um trecho.', 'autor': ''}, conta=None))

    def diligencia(self, destinatario, acao):
        return diligencias.salvar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Ana Lima', 'origem': None, 'acao': acao, 'responsavel': 'Ana Lima',
                                              'prazo': '2026-11-24', 'tipo': 'outro_lado', 'destinatario': destinatario}, 'criar', CONTA)

    def test_gerar_outro_lado(self):
        quando = {'data': '2026-11-20', 'hora': '10:00', 'fuso': 'America/Sao_Paulo'}
        d1 = self.diligencia('Secretário de Obras', 'Ouvir o secretário sobre o valor do contrato')
        d2 = self.diligencia('Assessoria da Prefeitura de Vila Serena', 'Ouvir a prefeitura sobre a obra parada')
        d3 = self.diligencia('Câmara Municipal', 'Ouvir a Câmara')
        gravar('outro_lado_listar_vazio', self.rota('outro-lado-listar'))
        gravar('outro_lado_listar_af01_vazio', self.rota('outro-lado-listar', {'afirmacao': 'AF-alpha-01'}))
        gravar('diligencias_outro_lado', diligencias.listar(self.root, 'alpha'))  # o que diligencias-listar devolve: a tela filtra as do tipo outro_lado
        c1 = self.rota('outro-lado-registrar', {**self.rid(), 'diligencia_id': d1['id'], 'canal': 'email', 'contatado_em': quando, 'afirmacoes': ['AF-alpha-01', 'AF-alpha-02'],
                                                  'resposta': {'forma': 'literal', 'texto': 'O valor do contrato foi de R$ 12 mil, conforme o aditivo.', 'recebida_em': '2026-11-22'},
                                                  'uso_na_materia': 'Citada no segundo parágrafo.'})
        gravar('outro_lado_registrado', c1)
        c2 = self.rota('outro-lado-registrar', {**self.rid(), 'diligencia_id': d2['id'], 'canal': 'telefone', 'contatado_em': quando, 'afirmacoes': ['AF-alpha-03'], 'sem_resposta_ate': '2026-11-24'})
        gravar('outro_lado_sem_resposta', c2)
        gravar('outro_lado_listar', self.rota('outro-lado-listar'))
        gravar('outro_lado_listar_af01', self.rota('outro-lado-listar', {'afirmacao': 'AF-alpha-01'}))
        gravar('outro_lado_listar_af02', self.rota('outro-lado-listar', {'afirmacao': 'AF-alpha-02'}))
        gravar('outro_lado_corrigido_resposta', self.rota('outro-lado-registrar', {**self.rid(), 'id': c2['id'], 'anterior_sha256': c2['sha256'],
                                                  'resposta': {'forma': 'resumo', 'texto': 'A assessoria disse que a obra aguarda licitação.', 'recebida_em': '2026-11-25'}, 'sem_resposta_ate': None}))
        self.recusa('erro_outro_lado_resposta_antes_do_contato', lambda: self.rota('outro-lado-registrar', {**self.rid(), 'diligencia_id': d3['id'], 'canal': 'oficio', 'contatado_em': quando,
                                                  'resposta': {'forma': 'literal', 'texto': 'x', 'recebida_em': '2026-11-10'}}))
        self.recusa('erro_outro_lado_nada_mudou', lambda: self.rota('outro-lado-registrar', {**self.rid(), 'id': c1['id'], 'anterior_sha256': c1['sha256'], 'canal': 'email'}))
        gravar('outro_lado_ligado', self.rota('outro-lado-registrar', {**self.rid(), 'id': c1['id'], 'anterior_sha256': c1['sha256'], 'afirmacoes': ['AF-alpha-01', 'AF-alpha-02', 'AF-alpha-03']}))

    def test_gerar_cena_das_tarjas_na_tela_da_entrega(self):
        """A AF apoiada em fonte protegida tem um nome e um telefone: o editor marca o nome e desfaz a tarja do telefone, e o resumo muda."""
        frase = 'Fulana de Tal atendeu pelo telefone (11) 98765-4321.'
        outro = self.criar(frase + ' A obra parou em abril.', titulo='Cena das tarjas')
        outro = self.vincular(outro, 0, [self.link(self.ia('E001'))])
        documento = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': documento['documento_id'],
                                      'documento_sha256': documento['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        self.record = outro
        self.classificar(0)
        self.classificar(1)
        self.justificar(1)
        self.rota('publicacao-registrar', {**self.rid(), 'texto_id': outro['id'], 'titulo': 'Cena das tarjas', 'veiculo': 'Jornal da Vila', 'autores': ['Rita Souza'],
                                          'url': 'https://jornal.example/cena', 'publicado_em': QUANDO, 'texto': frase + ' A obra parou em abril.'})
        gravar('cena_resumo_antes', self.rota('dossie-resumo', {'texto_id': outro['id']}))
        antes = self.rota('dossie-tarjas', {'texto_id': outro['id']})
        gravar('cena_tarjas_antes', antes)
        gravar('cena_tarja_marcar', self.rota('dossie-tarja', {**self.rid(), 'texto_id': outro['id'], 'acao': 'marcar', 'termo': 'Fulana de Tal'}))
        gravar('cena_tarja_reverter', self.rota('dossie-tarja', {**self.rid(), 'texto_id': outro['id'], 'acao': 'reverter', 'chave': antes['automaticas'][0]['chave'],
                                                                  'motivo': 'É o telefone da assessoria, público.'}))
        gravar('cena_tarjas_depois', self.rota('dossie-tarjas', {'texto_id': outro['id']}))
        gravar('cena_resumo_depois', self.rota('dossie-resumo', {'texto_id': outro['id']}))


if __name__ == '__main__':
    unittest.main(argv=['x', 'Gerar'], exit=False)
