"""Ativação do livro de registros (P66, commit 3): ficha, estado do caso, primeira passada, pendências na subida e o que o operador faz.

Mecanismos de mentira: «falso» e «origens», com registros em casos/<caso>/quadros/<nome>/<id>/NNNNNNNN_x.json. O «origens» de verdade (commit 4) é
carregado antes, guardado, trocado pelo de mentira e devolvido no fim de cada teste (``Base``); os testes dele estão em test_livro_origens.
O adaptador de ``apagamento.pendente_do_caso`` é trocado por um falso que responde ``nao`` (ver os testes do adaptador e das três respostas).
"""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import uuid

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import ativar_livro  # noqa: E402
from verificar_livro import main as verificar_livro_main  # noqa: E402
import livro_ativacao as ativacao  # noqa: E402
import livro_registros as livro  # noqa: E402

CASO = 'alpha'
INSTALACAO_NOVA_RODOU = []  # preenchido por AdaptadorDoApagamentoTest.test_instalacao_nova_...
COM_A_FUNCAO_RODOU = set()  # os test_com_a_funcao_de_verdade_* que rodaram (com a função presente, o test_zz_ reprova o pulo)


def _id():
    return 'F' + uuid.uuid4().hex


def _id_de(nome):
    """Um id no formato da coleção (R7 da Coruja: ``origens`` só aceita ``O`` e 32 hexadecimais)."""
    return livro.PREFIXOS.get(nome, 'F') + uuid.uuid4().hex


def _devolver(guardados):
    """Devolve o registro de mecanismos que o teste trocou: o «origens» de verdade fica para os outros testes do mesmo processo."""
    livro._MECANISMOS.clear()
    livro._MECANISMOS.update(guardados[0])
    livro._LEITORES.clear()
    livro._LEITORES.update(guardados[1])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        livro.esquecer_cache()
        self.addCleanup(livro.esquecer_cache)
        self.divergentes = set()
        # O «origens» de verdade se registra ao ser importado: carregado antes, a passada (que carrega os mecanismos) não o põe de volta no meio do teste.
        ativacao.carregar_mecanismos()
        self.addCleanup(_devolver, (dict(livro._MECANISMOS), dict(livro._LEITORES)))
        livro._MECANISMOS.clear()
        livro._LEITORES.clear()
        for nome in ('falso', 'origens'):
            livro.registrar_mecanismo(nome, self.pastas_de(nome), self.leitor)
        self.pendente = mock.patch.object(ativacao, '_pendente_do_caso', return_value=ativacao.NAO)
        self.pendente.start()
        self.addCleanup(self.pendente.stop)
        # A passada pergunta por todas as apurações de uma vez; aqui cada resposta é a do falso acima, e o teste que o troca dirige também a passada.
        self.pendentes = mock.patch.object(ativacao, '_pendentes_dos_casos', lambda root, casos: {c: ativacao._pendente_do_caso(root, c) for c in casos})
        self.pendentes.start()
        self.addCleanup(self.pendentes.stop)
        (self.root / 'casos' / CASO).mkdir(parents=True)

    def pastas_de(self, nome):
        def pastas(root, caso):
            base = root / 'casos' / caso / 'quadros' / nome
            return {p.name: p for p in sorted(base.glob(livro.PREFIXOS.get(nome, 'F') + '*'))} if base.is_dir() else {}
        return pastas

    def leitor(self, root, caso, registro):
        if registro in self.divergentes:
            raise ValueError('Histórico do registro divergente')

    def evento(self, registro, sequencia, valor, nome='falso', caso=CASO):
        caminho = self.root / 'casos' / caso / 'quadros' / nome / registro / f'{sequencia:08d}_{"a" * 32}.json'
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_bytes(json.dumps({'valor': valor}).encode('utf-8'))
        return caminho

    def livro_do(self, caso=CASO):
        return self.root / 'casos' / caso / livro.PASTA / livro.NOME

    def linhas(self, caso=CASO):
        return [json.loads(l) for l in self.livro_do(caso).read_bytes().split(b'\n') if l]

    def ficha(self, caso=CASO):
        return ativacao._caminho_da_ficha(self.root, caso)

    def problemas(self, caso=CASO):
        return [(p['problema'], p['gravidade']) for p in livro.conferir(self.root, caso)]


class AtivarCasoTest(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b = _id(), _id()
        self.evento(self.a, 1, 'a1')
        self.evento(self.a, 2, 'a2')
        self.evento(self.b, 1, 'b1')

    def test_ativar_atesta_os_registros_com_o_hash_de_hoje_e_grava_a_ficha_sem_id_do_caso(self):
        r = ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.assertEqual(r, {'registros': 2, 'divergentes': 0, 'linhas': 3})
        a1, a2, a0 = self.linhas()  # os atestados primeiro; a linha de ativação fecha o conjunto
        self.assertEqual((a0['tipo'], a0['por'], a0['registros'], a0['divergentes']), ('ativacao', 'caso_criado', 2, 0))
        self.assertEqual({(l['tipo'], l['r'], l['s']) for l in (a1, a2)}, {('atestado', self.a, 2), ('atestado', self.b, 1)})
        texto = self.ficha().read_text(encoding='utf-8')
        self.assertNotIn(CASO, texto, 'o id do caso só está no nome do arquivo')
        self.assertNotIn(self.a, texto)
        ficha = json.loads(texto)
        self.assertEqual((ficha['ativacao']['n'], ficha['ativacao']['hash']),
                         (3, hashlib.sha256(self.livro_do().read_bytes().split(b'\n')[2]).hexdigest()))
        self.assertEqual(ficha['ponta']['linhas'], 3)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertEqual(self.problemas(), [])
        self.assertFalse((self.root / 'casos/.livro' / '.ficha.tmp').exists())

    def test_registro_divergente_nao_e_atestado_e_o_livro_o_acusa(self):
        self.divergentes.add(self.b)
        r = ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.assertEqual((r['registros'], r['divergentes']), (1, 1))
        self.assertEqual(self.linhas()[-1]['divergentes'], 1)
        self.assertEqual(self.problemas(), [('registro_sem_linha', 'adulteracao')])

    def test_nao_reativa_sozinho_e_o_operador_so_refaz_a_ficha_sem_aceitar_a_troca(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        with self.assertRaisesRegex(ValueError, 'já foi ativado'):
            ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.evento(self.a, 2, 'forjado')
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])
        self.ficha().unlink()
        ativacao.ativar_caso(self.root, CASO, por='operador', razao='ficha_perdida', reativar=True)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')], 'reativar não atesta de novo: a troca continua acusada')
        self.assertEqual(len(self.linhas()), 3)

    def test_reativar_sem_o_livro_comeca_um_novo_com_o_que_esta_no_disco(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        import shutil
        shutil.rmtree(self.root / 'casos' / CASO / livro.PASTA)
        livro.esquecer_cache()
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'livro_ausente')
        ativacao.ativar_caso(self.root, CASO, por='operador', razao='livro_perdido', reativar=True)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertEqual(self.problemas(), [])

    def test_a_ativacao_incompleta_se_completa_sem_duplicar(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        antes = self.livro_do().read_bytes()
        linhas = antes.split(b'\n')
        self.livro_do().write_bytes(b'\n'.join(linhas[:1]) + b'\n')  # a queda deixou só um atestado: a linha de ativação vai por último
        self.ficha().unlink()
        livro.esquecer_cache()
        self.assertEqual([l['tipo'] for l in self.linhas()], ['atestado'])
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.assertEqual([l['tipo'] for l in self.linhas()], ['atestado', 'atestado', 'ativacao'])
        self.assertEqual(self.problemas(), [])
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')

    def test_caso_apagado_e_recriado_com_o_mesmo_id_ativa_de_novo_sem_herdar_a_cadeia(self):
        import shutil
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        shutil.rmtree(self.root / 'casos' / CASO)
        self.ficha().unlink()
        (self.root / 'casos' / CASO).mkdir()
        self.evento(_id(), 1, 'novo')
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertEqual(self.problemas(), [])

    def test_queda_depois_da_linha_de_ativacao_e_antes_da_ficha_so_refaz_a_ficha(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.ficha().unlink()
        livro.esquecer_cache()
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.assertEqual(len(self.linhas()), 3, 'nenhuma linha a mais')
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')

    def test_caso_com_apagamento_pendente_nao_ganha_ficha(self):
        with mock.patch.object(ativacao, '_pendente_do_caso', return_value=ativacao.SIM):
            self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'em_apagamento')
            with self.assertRaisesRegex(ValueError, 'apagamento pendente'):
                ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.assertFalse(self.ficha().exists())
        self.assertFalse(self.livro_do().exists())

    def test_quem_ativa_e_um_codigo_fechado_nunca_um_nome_e_a_razao_tambem(self):
        for por in ('  ', 'Maria da Silva', 'operador: maria', 'sistema: caso criado'):
            with self.subTest(por=por), self.assertRaisesRegex(ValueError, 'quem ativa'):
                ativacao.ativar_caso(self.root, CASO, por=por)
        with self.assertRaisesRegex(ValueError, 'razão'):
            ativacao.ativar_caso(self.root, CASO, por='operador', razao='a fonte Maria pediu')
        self.assertFalse(self.livro_do().exists())

    def test_o_livro_so_guarda_codigos_hashes_e_ids_no_formato_nunca_texto_livre(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        for linha in self.linhas():
            for chave, valor in linha.items():
                with self.subTest(linha=linha['n'], chave=chave):
                    if chave in ('n', 's', 'de', 'registros', 'divergentes'):
                        self.assertIsInstance(valor, int)
                    elif chave == 'tipo':
                        self.assertIn(valor, livro.CAMPOS)
                    elif chave == 'em':
                        self.assertTrue(livro._data_valida(valor))
                    elif chave in ('a', 'h', 'conjunto'):
                        self.assertTrue(valor is None or livro.HASH.fullmatch(valor))
                    elif chave == 'c':
                        self.assertIn(valor, livro.COLECOES | set(livro._MECANISMOS))
                    elif chave == 'r':
                        self.assertTrue(livro._formato_de(linha['c']).fullmatch(valor))
                    elif chave == 'por':
                        self.assertIn(valor, livro.POR | livro.ATIVADORES)
                    elif chave == 'razao':
                        self.assertIn(valor, livro.RAZOES)
                    else:
                        self.fail(f'campo inesperado: {chave}')

    def test_quem_ativa_e_obrigatorio_e_o_caso_precisa_existir(self):
        with self.assertRaisesRegex(ValueError, 'quem ativa'):
            ativacao.ativar_caso(self.root, CASO, por='  ')
        with self.assertRaisesRegex(ValueError, 'não encontrada'):
            ativacao.ativar_caso(self.root, 'beta', por='caso_criado')


class EstadoDoCasoTest(Base):
    def setUp(self):
        super().setUp()
        self.a = _id()
        self.evento(self.a, 1, 'a1')

    def test_pasta_do_livro_movida_para_fora_deixa_a_ficha_e_e_livro_ausente(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        destino = self.root / 'fora'
        (self.root / 'casos' / CASO / livro.PASTA).rename(destino)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'livro_ausente')
        self.assertTrue(self.ficha().exists(), 'a ficha fica fora da pasta do caso')
        destino.rename(self.root / 'casos' / CASO / livro.PASTA)
        livro.esquecer_cache()
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')

    def test_caso_movido_para_fora_e_devolvido_inteiro_continua_ativo(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        (self.root / 'casos' / CASO).rename(self.root / 'fora')
        (self.root / 'fora').rename(self.root / 'casos' / CASO)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')

    def test_caso_devolvido_sem_livro_nao_e_nunca_ativado_nem_se_reativa_na_partida(self):
        ativacao.passada_da_subida(self.root, retomado={})
        import shutil
        shutil.rmtree(self.root / 'casos' / CASO / livro.PASTA)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'livro_ausente')
        resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['primeira'], resumo['ativados']), (False, 0))
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'livro_ausente')

    def test_livro_trocado_por_outro_de_cadeia_consistente_nao_bate_com_a_ficha(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        original = self.livro_do().read_bytes()
        forjado = original.replace(b'"por":"caso_criado"', b'"por":"operador"', 1)
        self.assertNotEqual(forjado, original)
        # refaz a cadeia a partir da linha alterada para o livro continuar consistente
        linhas = [json.loads(l) for l in forjado.split(b'\n') if l]
        anterior, saida = None, []
        for linha in linhas:
            linha['a'] = anterior
            bruto = livro._serializar(linha)
            anterior = hashlib.sha256(bruto).hexdigest()
            saida.append(bruto)
        self.livro_do().write_bytes(b'\n'.join(saida) + b'\n')
        livro.esquecer_cache()
        self.assertEqual(livro.verificar(self.root, CASO)['problemas'], [])  # a cadeia confere
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'livro_diferente_da_ficha')

    def test_ficha_ilegivel_fecha_e_so_o_operador_refaz(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.ficha().write_bytes(b'{"quebrada"')
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ficha_ilegivel')
        with self.assertRaisesRegex(ValueError, 'ilegível'):
            ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        ativacao.ativar_caso(self.root, CASO, por='operador', razao='ficha_perdida', reativar=True)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')

    def test_ficha_com_formato_errado_e_ilegivel(self):
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        ficha = json.loads(self.ficha().read_text(encoding='utf-8'))
        ficha['ativacao']['hash'] = 'xyz'
        self.ficha().write_text(json.dumps(ficha), encoding='utf-8')
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ficha_ilegivel')

    def test_os_estados_que_fecham_sao_exatamente_os_que_nao_sao_inativo_nem_ativo(self):
        todos = {'inativo', 'ativo', 'nao_ativado', 'livro_ausente', 'livro_diferente_da_ficha', 'ficha_ilegivel', 'em_apagamento',
                'apagamento_incerto'}
        self.assertEqual(ativacao.ESTADOS_QUE_FECHAM, todos - {'inativo', 'ativo'})


class PassadaTest(Base):
    def setUp(self):
        super().setUp()
        self.a = _id()
        self.evento(self.a, 1, 'a1')
        (self.root / 'casos' / 'beta').mkdir()

    def test_antes_da_primeira_passada_o_estado_e_inativo(self):
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo')

    def falhar_na_ativacao(self, erro=lambda: RuntimeError('disco')):
        """``ativar_caso`` lança para CASO, e só para ele, enquanto o contexto dura."""
        ativar = ativacao.ativar_caso

        def ativar_ou_falhar(root, caso, **opcoes):
            if caso == CASO:
                raise erro()
            return ativar(root, caso, **opcoes)
        return mock.patch.object(ativacao, 'ativar_caso', ativar_ou_falhar)

    def registro_pendente(self):
        return json.loads((self.root / 'ajustes' / 'livro_pendente.json').read_text(encoding='utf-8'))

    def test_uma_apuracao_que_falha_nao_para_as_outras_e_vai_ao_log_sem_o_id(self):
        """R5: antes, a exceção de uma apuração parava a passada inteira. Decisão 3 do Maestro (03/12), que muda o R5: os ajustes da primeira passada não
        são gravados, e a apuração que falhou fica inativa, como antes do livro (era ``nao_ativado``, com todos os documentos protegidos); a pendência fica
        registrada, sem id."""
        with self.falhar_na_ativacao(), self.assertLogs('vlado.livro', 'ERROR') as erro:
            resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['ativados'], resumo['falhas'], resumo['falhas_de_ativacao'], resumo['ajustes_gravados']), (1, 1, 1, False))
        self.assertFalse((self.root / 'ajustes' / 'livro.json').exists())
        self.assertEqual(ativacao.estado_do_caso(self.root, 'beta')['estado'], 'ativo')
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo')  # sem ficha e sem ajustes: tudo como antes do livro
        self.assertIn('RuntimeError', erro.output[0])
        self.assertIn('a próxima subida tenta de novo', erro.output[0])
        self.assertNotIn(CASO, erro.output[0])
        registro = self.registro_pendente()
        self.assertEqual({k: registro[k] for k in ('formato', 'tentativas', 'falhas', 'causas')},
                         {'formato': 1, 'tentativas': 1, 'falhas': 1, 'causas': ['RuntimeError']})
        self.assertEqual(registro['desde'], registro['ultima_em'])
        for caso in (CASO, 'beta'):
            self.assertNotIn(caso, json.dumps(registro))

    def test_a_segunda_subida_sem_falha_ativa_a_que_falhou_grava_os_ajustes_e_apaga_a_pendencia(self):
        """Decisão 3, o teste que o Maestro pediu: falha na 1ª passada, inativa e sem ajustes; 2ª subida sem falha, ativa."""
        with self.falhar_na_ativacao(), self.assertLogs('vlado.livro', 'ERROR'):
            ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo')
        resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['primeira'], resumo['ativados'], resumo['falhas'], resumo['ajustes_gravados']), (True, 1, 0, True))
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertEqual(ativacao.ler_ficha(self.root, CASO)[1]['por'], 'primeira_passada')
        self.assertEqual(ativacao.ler_ajustes(self.root)[0], 'ok')
        self.assertEqual(sorted(p.name for p in (self.root / 'ajustes').iterdir()), ['livro.json'])
        self.assertIsNone(ativacao.ativacao_pendente(self.root))

    def apagar_a_mao_a_ficha_e_os_ajustes(self):
        """O cenário do C7 da segunda passada da Tranca: depois da primeira passada, a ficha de CASO e ``ajustes/livro.json`` apagados à mão."""
        ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.ficha().unlink()
        (self.root / 'ajustes' / 'livro.json').unlink()

    def test_c7_ficha_e_ajustes_apagados_a_mao_avisam_no_log_uma_vez_sem_id_e_o_estado_segue_o_de_antes(self):
        self.apagar_a_mao_a_ficha_e_os_ajustes()
        with self.assertLogs('vlado.livro', 'WARNING') as aviso:
            self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo', 'o estado não muda: só o log avisa')
        self.assertEqual(len(aviso.output), 1)
        self.assertIn('o registro da primeira passada (ajustes/livro.json) não existe', aviso.output[0])
        self.assertIn('até a próxima subida', aviso.output[0])
        for caso in (CASO, 'beta'):
            self.assertNotIn(caso, aviso.output[0])
        with self.assertNoLogs('vlado.livro', 'WARNING'):
            ativacao.estado_do_caso(self.root, CASO)  # uma linha por processo, não por resposta
        self.assertEqual(ativacao.estado_do_caso(self.root, 'beta')['estado'], 'ativo')

    def test_c7_a_subida_seguinte_avisa_e_refaz_a_ficha_pela_linha_de_ativacao_que_o_livro_tinha(self):
        ativacao.passada_da_subida(self.root, retomado={})
        antes = ativacao.ler_ficha(self.root, CASO)[1]
        self.ficha().unlink()
        (self.root / 'ajustes' / 'livro.json').unlink()
        with self.assertLogs('vlado.livro', 'WARNING') as aviso:
            resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertTrue(resumo['ajustes_sumidos'])
        self.assertTrue(any('A primeira passada roda de novo' in linha for linha in aviso.output), aviso.output)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertEqual(ativacao.ler_ficha(self.root, CASO)[1]['ativacao'], antes['ativacao'])
        self.assertFalse(ativacao.passada_da_subida(self.root, retomado={})['ajustes_sumidos'], 'com os ajustes de volta, nada a avisar')

    def test_c7_sem_aviso_na_instalacao_nova_nem_na_primeira_passada_adiada(self):
        fichas = self.root / 'casos' / '.livro'
        fichas.mkdir()
        (fichas / ativacao.FICHA_TEMPORARIA).write_bytes(b'{}')  # a pasta das fichas com só um temporário: ficha nenhuma, nenhum sinal
        with self.assertNoLogs('vlado.livro', 'WARNING'):
            self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo')  # instalação nova: nenhuma ficha
        with self.falhar_na_ativacao(), self.assertLogs('vlado.livro', 'ERROR'):
            ativacao.passada_da_subida(self.root, retomado={})  # beta ganha ficha, CASO falha: a pendência fica gravada
        with self.assertNoLogs('vlado.livro', 'WARNING'):
            self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo')
            self.assertFalse(ativacao.passada_da_subida(self.root, retomado={})['ajustes_sumidos'])
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')

    def test_cada_subida_com_falha_conta_uma_tentativa_e_o_desde_fica_o_da_primeira(self):
        with self.falhar_na_ativacao(), self.assertLogs('vlado.livro', 'ERROR'):
            ativacao.passada_da_subida(self.root, retomado={})
        primeiro = self.registro_pendente()
        negado = lambda: PermissionError(13, 'negado', str(self.root / 'casos' / CASO))  # noqa: E731
        with self.falhar_na_ativacao(negado), mock.patch.object(ativacao, '_agora', return_value='2099-01-01T00:00:00'), \
                self.assertLogs('vlado.livro', 'ERROR') as erro:
            ativacao.passada_da_subida(self.root, retomado={})
        segundo = self.registro_pendente()
        self.assertEqual((segundo['desde'], segundo['ultima_em'], segundo['tentativas'], segundo['causas']),
                         (primeiro['desde'], '2099-01-01T00:00:00', 2, ['PermissionError 13']))
        self.assertIn('PermissionError 13', erro.output[0])
        for indevido in (CASO, 'negado', str(self.root)):
            self.assertNotIn(indevido, erro.output[0])
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo')

    def test_a_falha_de_pendencia_numa_apuracao_com_ficha_nao_segura_os_ajustes(self):
        """Só a ativação que falha segura os ajustes: o estado da apuração que já tem ficha não depende deles."""
        ativacao.ativar_caso(self.root, 'beta', por='caso_criado')
        with mock.patch.object(ativacao, 'resolver_pendencias_da_subida', side_effect=OSError(5, 'E/S')), \
                self.assertLogs('vlado.livro', 'ERROR') as erro:
            resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['ativados'], resumo['falhas'], resumo['falhas_de_ativacao'], resumo['ajustes_gravados']), (1, 1, 0, True))
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertIn('OSError 5', erro.output[0])
        self.assertFalse((self.root / 'ajustes' / 'livro_pendente.json').exists())

    def test_a_causa_traz_o_tipo_e_o_numero_do_sistema_e_nunca_a_mensagem(self):
        self.assertEqual(ativacao.causa(PermissionError(13, 'negado', f'C:/dados/casos/{CASO}/livro')), 'PermissionError 13')
        self.assertEqual(ativacao.causa(ValueError(f'Apuração {CASO} sem livro')), 'ValueError')
        self.assertEqual(ativacao.causa(OSError('sem número')), 'OSError')

    def test_a_ativacao_pendente_conta_na_hora_inclusive_a_apuracao_posta_a_mao_e_diz_desde_quando(self):
        """A condição da decisão 3: o diagnóstico do operador diz quantas apurações e desde quando, e a apuração posta à mão no intervalo aparece também.
        Mostra-se na partida (``avisos_da_subida``) e em ``scripts/verificar_livro.py`` sem apuração."""
        self.assertEqual(ativacao.ativacao_pendente(self.root), {'apuracoes': 2, 'desde': None, 'tentativas': 0, 'causas': []})  # passada por rodar
        with self.falhar_na_ativacao(), self.assertLogs('vlado.livro', 'ERROR'):
            ativacao.passada_da_subida(self.root, retomado={})
        desde = self.registro_pendente()['desde']
        self.assertEqual(ativacao.ativacao_pendente(self.root), {'apuracoes': 1, 'desde': desde, 'tentativas': 1, 'causas': ['RuntimeError']})
        (self.root / 'casos' / 'gama').mkdir()  # posta à mão depois da falha
        self.assertEqual(ativacao.ativacao_pendente(self.root)['apuracoes'], 2)
        linhas = ativacao.avisos_da_subida(self.root)
        self.assertEqual(len(linhas), 1)
        self.assertIn(f'ativação do livro de registros pendente: 2 apuração(ões) sem ficha, desde {desde} (UTC); 1 subida(s) com falha, causa: '
                      'RuntimeError.', linhas[0])
        for caso in (CASO, 'beta', 'gama'):
            self.assertNotIn(caso, linhas[0])
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            self.assertEqual(verificar_livro_main(['--raiz', str(self.root)]), 0)
        self.assertEqual(json.loads(saida.getvalue())['ativacao_pendente']['apuracoes'], 2)
        with mock.patch.object(ativacao, '_pendente_do_caso', side_effect=lambda root, caso: ativacao.SIM if caso == 'gama' else ativacao.NAO):
            self.assertEqual(ativacao.ativacao_pendente(self.root)['apuracoes'], 1)  # a que está em apagamento não conta
        ativacao.passada_da_subida(self.root, retomado={})  # a passada que se completa ativa a que falhou e a posta à mão
        self.assertIsNone(ativacao.ativacao_pendente(self.root))
        self.assertEqual(ativacao.avisos_da_subida(self.root), [])
        self.assertEqual(ativacao.estado_do_caso(self.root, 'gama')['estado'], 'ativo')

    def test_o_registro_da_pendencia_ilegivel_aparece_e_a_proxima_falha_o_refaz(self):
        (self.root / 'ajustes').mkdir()
        (self.root / 'ajustes' / 'livro_pendente.json').write_text('{', encoding='utf-8')
        self.assertEqual(ativacao.ativacao_pendente(self.root)['registro'], 'ilegivel')
        with self.falhar_na_ativacao(), self.assertLogs('vlado.livro', 'ERROR'):
            ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual(self.registro_pendente()['tentativas'], 1)
        self.assertNotIn('registro', ativacao.ativacao_pendente(self.root))

    def test_a_subida_roda_a_passada_sob_a_trava_do_cadastro_e_sem_a_retomada_nao_roda(self):
        import trava_cadastro
        vistos, passada = [], ativacao.passada_da_subida

        def passada_vista(root, retomado):
            vistos.append(trava_cadastro.em_uso_neste_processo(root))
            return passada(root, retomado)
        with mock.patch.object(ativacao, 'passada_da_subida', passada_vista):
            linhas = ativacao.subida(self.root, None)
            self.assertEqual(vistos, [])
            self.assertEqual(len(linhas), 1)
            self.assertIn('pendente: 2 apuração(ões) sem ficha. Elas seguem como antes do livro', linhas[0])
            self.assertEqual(ativacao.subida(self.root, {}), [])
        self.assertEqual(vistos, [True])
        self.assertFalse(trava_cadastro.em_uso_neste_processo(self.root))
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')

    def test_a_subida_nunca_para_o_servidor_vai_ao_log_pela_causa_e_registra_a_pendencia(self):
        with mock.patch.object(ativacao, 'carregar_mecanismos', side_effect=OSError(28, 'disco cheio')), \
                self.assertLogs('vlado.livro', 'ERROR') as erro:
            linhas = ativacao.subida(self.root, {})
        self.assertIn('a passada da subida não se completou (OSError 28); o servidor sobe assim mesmo', erro.output[0])
        self.assertNotIn(CASO, '\n'.join(erro.output))
        self.assertFalse((self.root / 'ajustes' / 'livro.json').exists())
        registro = self.registro_pendente()
        self.assertEqual((registro['tentativas'], registro['falhas'], registro['causas']), (1, None, ['OSError 28']))
        self.assertEqual(len(linhas), 1)
        self.assertIn('pendente: 2 apuração(ões) sem ficha, desde', linhas[0])
        self.assertIn('1 subida(s) com falha, causa: OSError 28', linhas[0])
        with mock.patch.object(ativacao, 'ler_ajustes', side_effect=OSError(5, 'E/S')):
            self.assertEqual(ativacao.avisos_da_subida(self.root),
                             ['Partida: o estado da ativação do livro de registros não pôde ser lido (OSError 5).'])

    def test_a_primeira_passada_ativa_os_casos_e_grava_os_ajustes_sem_id_de_caso(self):
        resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['rodou'], resumo['primeira'], resumo['ativados']), (True, True, 2))
        for caso in (CASO, 'beta'):
            self.assertEqual(ativacao.estado_do_caso(self.root, caso)['estado'], 'ativo')
        ajustes = json.loads((self.root / 'ajustes' / 'livro.json').read_text(encoding='utf-8'))
        self.assertEqual(set(ajustes), {'formato', 'ativado_em', 'primeira_passada_em'})
        self.assertNotIn('alpha', json.dumps(ajustes))
        self.assertNotIn('beta', json.dumps(ajustes))
        self.assertNotIn('Ana', json.dumps(ajustes))

    def test_depois_da_primeira_passada_a_partida_nao_ativa_caso_nenhum(self):
        ativacao.passada_da_subida(self.root, retomado={})
        (self.root / 'casos' / 'gama').mkdir()
        (self.root / 'casos' / 'gama' / 'x.txt').write_text('copiado', encoding='utf-8')
        resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['primeira'], resumo['ativados']), (False, 0))
        self.assertEqual(ativacao.estado_do_caso(self.root, 'gama')['estado'], 'nao_ativado')
        self.assertFalse(ativacao._caminho_da_ficha(self.root, 'gama').exists())

    def test_so_o_produto_ou_o_operador_ativam_depois(self):
        ativacao.passada_da_subida(self.root, retomado={})
        (self.root / 'casos' / 'gama').mkdir()
        ativacao.ativar_caso(self.root, 'gama', por='caso_criado')
        self.assertEqual(ativacao.estado_do_caso(self.root, 'gama')['estado'], 'ativo')

    def test_sem_a_retomada_do_apagamento_a_passada_nao_faz_nada(self):
        resumo = ativacao.passada_da_subida(self.root, retomado=None)
        self.assertEqual(resumo['rodou'], False)
        self.assertFalse((self.root / 'ajustes' / 'livro.json').exists())
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo')

    def test_caso_em_apagamento_fica_sem_ficha_e_e_contado_e_a_passada_nao_termina_em_falso(self):
        with mock.patch.object(ativacao, '_pendente_do_caso',
                               side_effect=lambda root, caso: ativacao.SIM if caso == 'beta' else ativacao.NAO):
            resumo = ativacao.passada_da_subida(self.root, retomado={})
            self.assertEqual((resumo['ativados'], resumo['em_apagamento']), (1, 1))
            self.assertFalse(ativacao._caminho_da_ficha(self.root, 'beta').exists())
            self.assertEqual(ativacao.estado_do_caso(self.root, 'beta')['estado'], 'em_apagamento')

    def test_o_temporario_da_ficha_e_dos_ajustes_e_apagado_na_partida_e_na_mesma_escrita(self):
        (self.root / 'casos' / '.livro').mkdir(parents=True)
        (self.root / 'ajustes').mkdir()
        (self.root / 'casos' / '.livro' / '.ficha.tmp').write_bytes(b'sobra de uma queda')
        (self.root / 'ajustes' / '.livro.tmp').write_bytes(b'sobra de uma queda')
        ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual(sorted(p.name for p in (self.root / 'casos' / '.livro').iterdir()), ['alpha.json', 'beta.json'])
        self.assertEqual(sorted(p.name for p in (self.root / 'ajustes').iterdir()), ['livro.json'])

    def test_a_ficha_nao_tem_o_id_nem_no_nome_do_temporario(self):
        self.assertNotIn(CASO, ativacao.FICHA_TEMPORARIA + ativacao.AJUSTES_TEMPORARIO)


class PendenciaNaSubidaTest(Base):
    def setUp(self):
        super().setUp()
        self.evento(_id(), 1, 'base')
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')

    def intencao(self, nome, registro, valor, escrever_evento):
        dados = json.dumps({'valor': valor}).encode('utf-8')
        n = livro.acrescentar(self.root, CASO, 'intencao', c=nome, r=registro, s=1, h=hashlib.sha256(dados).hexdigest())
        if escrever_evento:
            self.evento(registro, 1, valor, nome=nome)
        return n

    def test_intencao_com_evento_que_bate_ganha_a_confirmacao(self):
        for nome in ('falso', 'origens'):
            self.intencao(nome, _id_de(nome), 'x', True)
        resumo = ativacao.resolver_pendencias_da_subida(self.root, CASO)
        self.assertEqual(resumo, {'confirmadas': 2, 'abandonadas': 0, 'pendentes': 0, 'falhas': 0})
        self.assertEqual(self.problemas(), [])

    def test_um_registro_que_falha_nao_para_os_outros(self):
        """R5: a falha de um registro (aqui, o disco ao encerrar) conta em ``falhas`` e a pendência dele fica aberta; o outro é encerrado."""
        for _ in range(2):
            self.intencao('falso', _id(), 'x', True)
        encerrar, chamadas = livro.encerrar_pendencia, []

        def encerrar_ou_falhar(*args, **opcoes):
            chamadas.append(1)
            if len(chamadas) == 1:
                raise OSError('disco')
            return encerrar(*args, **opcoes)
        with mock.patch.object(livro, 'encerrar_pendencia', encerrar_ou_falhar):
            resumo = ativacao.resolver_pendencias_da_subida(self.root, CASO)
        self.assertEqual(resumo, {'confirmadas': 1, 'abandonadas': 0, 'pendentes': 0, 'falhas': 1})
        self.assertEqual(len(livro.pendencias(self.root, CASO)), 1)

    def test_intencao_sem_evento_vira_abandono_da_partida_fora_de_origens(self):
        self.intencao('falso', _id(), 'x', False)
        resumo = ativacao.resolver_pendencias_da_subida(self.root, CASO)
        self.assertEqual(resumo, {'confirmadas': 0, 'abandonadas': 1, 'pendentes': 0, 'falhas': 0})
        self.assertEqual(livro._carregar(self.livro_do())[0].abandonos[-1]['por'], 'partida')
        self.assertEqual(self.problemas(), [])

    def test_em_origens_a_partida_nao_tira_a_pendencia_e_continua_protegendo_todos(self):
        r = _id_de('origens')
        self.intencao('origens', r, 'x', False)
        resumo = ativacao.resolver_pendencias_da_subida(self.root, CASO)
        self.assertEqual(resumo, {'confirmadas': 0, 'abandonadas': 0, 'pendentes': 1, 'falhas': 0})
        self.assertEqual(self.problemas(), [('pendente', 'pendencia')])
        resumo = ativacao.passada_da_subida(self.root, retomado={})  # reiniciar não muda nada
        self.assertEqual(resumo['pendencias']['pendentes'], 1)
        self.assertEqual(self.problemas(), [('pendente', 'pendencia')])

    def test_intencao_com_outro_conteudo_no_lugar_e_adulteracao_e_nada_a_encerra(self):
        r = _id()
        self.intencao('falso', r, 'x', False)
        self.evento(r, 1, 'outro', nome='falso')
        resumo = ativacao.resolver_pendencias_da_subida(self.root, CASO)
        self.assertEqual(resumo['pendentes'], 1)
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])

    def test_o_operador_encerra_a_pendencia_de_origens_com_razao_e_fica_no_livro(self):
        r = _id_de('origens')
        self.intencao('origens', r, 'x', False)
        with self.assertRaisesRegex(ValueError, 'razão'):
            ativacao.encerrar_pendencia_do_operador(self.root, CASO, r, razao=' ')
        self.assertEqual(ativacao.encerrar_pendencia_do_operador(self.root, CASO, r, razao='queda_na_gravacao'), 'abandonada')
        abandono = [l for l in self.linhas() if l['tipo'] == 'abandono'][-1]
        self.assertEqual((abandono['por'], abandono['razao']), ('operador', 'queda_na_gravacao'))
        with self.assertRaisesRegex(ValueError, 'não tem gravação pendente'):
            ativacao.encerrar_pendencia_do_operador(self.root, CASO, r, razao='outra')


class ReconciliarTest(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b = _id(), _id()
        self.evento(self.a, 1, 'a1')
        self.evento(self.b, 1, 'b1')
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')

    def test_evento_acrescentado_por_versao_antiga_e_reconciliado_com_razao(self):
        self.evento(self.a, 2, 'a2')
        self.evento(self.a, 3, 'a3')
        novo = _id()
        self.evento(novo, 1, 'n1')
        self.assertEqual(sorted(p for p, _ in self.problemas()), ['evento_sem_linha', 'registro_sem_linha'])
        self.assertEqual(ativacao.reconciliar(self.root, CASO, razao='versao_antiga'), {'reconciliados': 2, 'recusados': 0})
        self.assertEqual(self.problemas(), [])
        ultima = [l for l in self.linhas() if l['tipo'] == 'reconciliacao']
        self.assertEqual({(l['r'], l['s'], l['por']) for l in ultima}, {(self.a, 3, 'operador'), (novo, 1, 'operador')})

    def test_evento_trocado_nao_se_reconcilia_e_continua_acusado(self):
        self.evento(self.a, 1, 'forjado')
        r = ativacao.reconciliar(self.root, CASO, razao='conferido_a_mao')
        self.assertEqual(r, {'reconciliados': 0, 'recusados': 0})
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])

    def test_extra_com_historico_divergente_nao_e_reconciliado(self):
        self.evento(self.a, 2, 'a2')
        self.divergentes.add(self.a)
        r = ativacao.reconciliar(self.root, CASO, razao='conferido_a_mao')
        self.assertEqual(r, {'reconciliados': 0, 'recusados': 1})
        self.assertEqual(self.problemas(), [('evento_sem_linha', 'adulteracao')])

    def test_extra_sobre_evento_trocado_e_recusado(self):
        self.evento(self.a, 1, 'forjado')
        self.evento(self.a, 2, 'a2')
        self.assertEqual(ativacao.reconciliar(self.root, CASO, razao='conferido_a_mao'), {'reconciliados': 0, 'recusados': 1})

    def test_exige_razao_e_caso_ativado(self):
        with self.assertRaisesRegex(ValueError, 'razão'):
            ativacao.reconciliar(self.root, CASO, razao='')
        (self.root / 'casos' / 'beta').mkdir()
        with self.assertRaisesRegex(ValueError, 'não está ativado'):
            ativacao.reconciliar(self.root, 'beta', razao='outra')


class OperadorTest(Base):
    def setUp(self):
        super().setUp()
        self.evento(_id(), 1, 'a1')

    def roda(self, *argumentos):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = ativar_livro.main(['--raiz', str(self.root), *argumentos])
        return codigo, saida.getvalue()

    def test_sem_a_confirmacao_de_servidor_parado_ou_sem_razao_recusa(self):
        for argumentos in (['--caso', CASO, '--razao', 'x'], ['--servidor-parado', '--caso', CASO], ['--servidor-parado', '--caso', CASO, '--razao', '  ']):
            with self.subTest(argumentos=argumentos), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as erro:
                self.roda(*argumentos)
            self.assertEqual(erro.exception.code, 2)
        self.assertFalse(self.ficha().exists())

    def test_ativar_pelo_operador_grava_a_razao_e_quem_no_livro(self):
        codigo, saida = self.roda('--servidor-parado', '--caso', CASO, '--razao', 'outra')
        self.assertEqual(codigo, 0)
        self.assertEqual(json.loads(saida)['registros'], 1)
        ativacao_linha = self.linhas()[-1]
        self.assertEqual((ativacao_linha['por'], ativacao_linha['razao']), ('operador', 'outra'))

    def test_a_passada_e_a_reconciliacao_pelo_operador(self):
        self.assertEqual(self.roda('--servidor-parado', '--passada', '--razao', 'outra')[0], 0)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertEqual(self.roda('--servidor-parado', '--reconciliar', CASO, '--razao', 'outra')[0], 0)


class AdaptadorDoApagamentoTest(Base):
    """R6: ``apagamento.pendente_do_caso`` responde ``sim``, ``nao`` ou ``nao_sei`` e lança ``TypeError`` se usada como booleano."""

    def sem_falso(self):
        for falso in (self.pendente, self.pendentes):
            falso.stop()
            self.addCleanup(falso.start)

    def test_sem_a_funcao_o_adaptador_fecha_e_avisa_uma_vez(self):
        self.sem_falso()
        import apagamento
        ativacao._AVISADOS.discard('sem_funcao')
        with mock.patch.object(apagamento, 'pendente_do_caso', None, create=True), \
                self.assertLogs('vlado.livro', 'WARNING') as aviso:
            self.assertEqual(ativacao._pendente_do_caso(self.root, CASO), ativacao.SIM)
            self.assertEqual(ativacao._pendente_do_caso(self.root, CASO), ativacao.SIM)
        self.assertEqual(len(aviso.output), 1, 'a falta da função vai ao log uma vez, não a cada pergunta')
        self.assertIn('apagamento.pendente_do_caso', aviso.output[0])

    def test_as_tres_respostas_sao_comparadas_e_nunca_usadas_como_booleano(self):
        self.sem_falso()
        import apagamento

        class Resposta(str):  # como a do apagamento: sem valor de verdade
            def __bool__(self):
                raise TypeError('compare com SIM, NAO ou NAO_SEI')
        for texto in ('sim', 'nao', 'nao_sei'):
            with self.subTest(resposta=texto), \
                    mock.patch.object(apagamento, 'pendente_do_caso', return_value=Resposta(texto), create=True):
                resposta = ativacao._pendente_do_caso(self.root, CASO)
            self.assertEqual((resposta, type(resposta)), (texto, str))

    def test_a_pergunta_de_todas_as_apuracoes_compara_cada_resposta_e_a_que_falta_fecha(self):
        """Pedido da Tranca: cada resposta de ``pendente_dos_casos`` é comparada com sim, nao e nao_sei, nunca usada como booleano; a apuração sem
        resposta vale ``sim``; um valor desconhecido fecha só a sua apuração e vai ao log."""
        self.sem_falso()
        import apagamento

        class Resposta(str):  # como a do apagamento: sem valor de verdade
            def __bool__(self):
                raise TypeError('compare com SIM, NAO ou NAO_SEI')
        respostas = {'a': Resposta('sim'), 'b': Resposta('nao'), 'c': Resposta('nao_sei'), 'd': 'talvez'}
        with mock.patch.object(apagamento, 'pendente_dos_casos', return_value=respostas, create=True), \
                self.assertLogs('vlado.livro', 'ERROR') as erro:
            obtidas = ativacao._pendentes_dos_casos(self.root, ['a', 'b', 'c', 'd', 'e'])
        self.assertEqual(obtidas, {'a': 'sim', 'b': 'nao', 'c': 'nao_sei', 'd': 'sim', 'e': 'sim'})
        self.assertEqual({type(v) for v in obtidas.values()}, {str})
        self.assertEqual(len(erro.output), 1, erro.output)
        self.assertIn('apagamento.pendente_dos_casos', erro.output[0])

    def test_a_pergunta_de_todas_as_apuracoes_que_lanca_ou_nao_devolve_dicionario_fecha_todas(self):
        self.sem_falso()
        import apagamento
        for nome, efeito in (('lança', {'side_effect': RuntimeError('x')}), ('lista', {'return_value': ['nao']}), ('None', {'return_value': None})):
            with self.subTest(resposta=nome), mock.patch.object(apagamento, 'pendente_dos_casos', create=True, **efeito), \
                    self.assertLogs('vlado.livro', 'ERROR') as erro:
                self.assertEqual(ativacao._pendentes_dos_casos(self.root, [CASO, 'beta']), {CASO: 'sim', 'beta': 'sim'})
            self.assertIn('apagamento.pendente_dos_casos', erro.output[0])

    def test_sem_a_pergunta_de_todas_as_apuracoes_pergunta_uma_a_uma(self):
        self.sem_falso()
        import apagamento
        perguntas = []

        def pendente_do_caso(root, caso):
            perguntas.append(caso)
            return ativacao.NAO
        with mock.patch.object(apagamento, 'pendente_dos_casos', None, create=True), \
                mock.patch.object(apagamento, 'pendente_do_caso', pendente_do_caso, create=True):
            self.assertEqual(ativacao._pendentes_dos_casos(self.root, [CASO, 'beta']), {CASO: 'nao', 'beta': 'nao'})
        self.assertEqual(perguntas, [CASO, 'beta'])

    def com_a_funcao_de_verdade(self):
        """Sem o falso do Base: ``apagamento.pendente_do_caso`` de verdade, com as pastas em disco. Pulado enquanto a função não existe (no merge, o
        ``test_zz_`` reprova o pulo)."""
        import apagamento
        if not hasattr(apagamento, 'pendente_do_caso'):
            self.skipTest('a função entra no merge com a lancamento/apagamento: este teste vale lá')
        self.sem_falso()
        COM_A_FUNCAO_RODOU.add(self._testMethodName)
        return apagamento

    def manifesto(self, apagamento, caso):
        """Um apagamento de ``caso`` em curso: o manifesto que ele grava antes de tirar qualquer coisa (só o que ``pendente_do_caso`` lê dele)."""
        item = uuid.uuid4().hex
        caminho = self.root / apagamento.MANIFESTOS / f'{item}.json'
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps({'fase': 'renomeando', 'item': {'id': item, 'tipo': 'caso', 'caso': caso}}), encoding='utf-8')

    def test_com_a_funcao_de_verdade_o_manifesto_do_caso_fecha_nos_tres_consumidores(self):
        """«sim»: o estado fecha (em_apagamento), a ativação recusa e a passada não ativa o caso."""
        apagamento = self.com_a_funcao_de_verdade()
        self.evento(_id(), 1, 'a1')
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        (self.root / 'casos' / 'beta').mkdir()
        for caso in (CASO, 'beta'):
            self.manifesto(apagamento, caso)
        self.assertEqual(ativacao._pendente_do_caso(self.root, CASO), ativacao.SIM)
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'em_apagamento')
        with self.assertRaisesRegex(ValueError, 'apagamento pendente'):
            ativacao.ativar_caso(self.root, 'beta', por='caso_criado')
        resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['ativados'], resumo['em_apagamento']), (0, 2))
        self.assertFalse(self.ficha('beta').exists())

    def test_com_a_funcao_de_verdade_a_orfa_de_caso_desconhecido_vale_nao_sei_nos_tres_consumidores(self):
        """«nao_sei» (quarentena sem manifesto e sem registro que diga o caso): a criação e a primeira passada ativam; depois dela, o caso com ficha e
        livro batendo segue ativo e o caso sem ficha fecha (apagamento_incerto)."""
        apagamento = self.com_a_funcao_de_verdade()
        orfa = self.root / 'casos' / apagamento.QUARENTENA / uuid.uuid4().hex
        orfa.mkdir(parents=True)
        (orfa / '0').write_bytes(b'{}')
        self.evento(_id(), 1, 'a1')
        self.assertEqual(ativacao._pendente_do_caso(self.root, CASO), ativacao.NAO_SEI)
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        (self.root / 'casos' / 'beta').mkdir()
        resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['ativados'], resumo['em_apagamento']), (1, 0))
        (self.root / 'casos' / 'gama').mkdir()
        estados = {caso: ativacao.estado_do_caso(self.root, caso)['estado'] for caso in (CASO, 'beta', 'gama')}
        self.assertEqual(estados, {CASO: 'ativo', 'beta': 'ativo', 'gama': 'apagamento_incerto'})

    def test_com_a_funcao_de_verdade_o_que_espera_de_outro_caso_vale_nao_nos_tres_consumidores(self):
        """«nao» (o apagamento em curso é de outro caso, e as pastas existem): tudo como sem apagamento nenhum."""
        apagamento = self.com_a_funcao_de_verdade()
        self.manifesto(apagamento, 'outro')
        for volume in apagamento.VOLUMES:
            (self.root / volume / apagamento.QUARENTENA).mkdir(parents=True, exist_ok=True)
        self.evento(_id(), 1, 'a1')
        self.assertEqual(ativacao._pendente_do_caso(self.root, CASO), ativacao.NAO)
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        (self.root / 'casos' / 'beta').mkdir()
        resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['ativados'], resumo['em_apagamento']), (1, 0))
        (self.root / 'casos' / 'gama').mkdir()
        estados = {caso: ativacao.estado_do_caso(self.root, caso)['estado'] for caso in (CASO, 'beta', 'gama')}
        self.assertEqual(estados, {CASO: 'ativo', 'beta': 'ativo', 'gama': 'nao_ativado'})

    def test_instalacao_nova_sem_lixeira_nem_conversas_ativa_o_livro_ao_criar_a_apuracao(self):
        """Com a função da Tranca de verdade (sem o falso do Base): volume que ainda não existe é «não»; sem isto ``ativar_caso`` lançaria em toda instalação nova."""
        import apagamento
        if not hasattr(apagamento, 'pendente_do_caso'):
            self.skipTest('a função entra no merge com a lancamento/apagamento: este teste vale lá')
        self.pendente.stop()
        self.addCleanup(self.pendente.start)
        INSTALACAO_NOVA_RODOU.append(True)  # o teste seguinte reprova se a função existe e este foi pulado (no merge, pulo é falha)
        self.assertFalse((self.root / 'lixeira').exists())
        self.assertFalse((self.root / 'conversas').exists())
        self.evento(_id(), 1, 'primeiro')
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')

    def test_zz_com_a_funcao_de_verdade_presente_nenhum_teste_dela_foi_pulado(self):
        """O unittest roda os métodos em ordem alfabética (e o pytest, na do arquivo): este vem depois dos que usam a função de verdade. Sozinho (com a
        função presente) também reprova: os outros têm de rodar junto."""
        import apagamento
        com_a_funcao = {nome for nome in dir(type(self)) if nome.startswith('test_com_a_funcao_de_verdade_')}
        if hasattr(apagamento, 'pendente_do_caso'):
            self.assertTrue(INSTALACAO_NOVA_RODOU, 'apagamento.pendente_do_caso existe e o teste da instalação nova não rodou (pulado ou filtrado): no merge isso é falha')
            self.assertEqual(COM_A_FUNCAO_RODOU, com_a_funcao,
                             'apagamento.pendente_do_caso existe e um teste com a função de verdade não rodou (pulado ou filtrado): no merge isso é falha')
        else:
            self.assertFalse(INSTALACAO_NOVA_RODOU)
            self.assertFalse(COM_A_FUNCAO_RODOU)

    def test_excecao_ou_valor_desconhecido_fecham_e_vao_ao_log(self):
        self.sem_falso()
        import apagamento
        efeitos = [('lança', {'side_effect': RuntimeError('x')})] + [
            (repr(valor), {'return_value': valor}) for valor in (True, False, None, 0, 'talvez', 'SIM', b'nao')]
        for nome, efeito in efeitos:
            with self.subTest(resposta=nome), mock.patch.object(apagamento, 'pendente_do_caso', create=True, **efeito), \
                    self.assertLogs('vlado.livro', 'ERROR') as erro:
                self.assertEqual(ativacao._pendente_do_caso(self.root, CASO), ativacao.SIM)
            self.assertIn('apagamento.pendente_do_caso', erro.output[0])


class TresRespostasTest(Base):
    """R6: o que ``sim``, ``nao`` e ``nao_sei`` fazem na criação, na primeira passada e no estado do caso, e quantas vezes se pergunta."""

    def setUp(self):
        super().setUp()
        self.evento(_id(), 1, 'a1')

    def responde(self, resposta):
        return mock.patch.object(ativacao, '_pendente_do_caso', return_value=resposta)

    def test_nao_sei_na_criacao_ativa_e_com_ficha_e_livro_batendo_segue_ativo(self):
        with self.responde(ativacao.NAO_SEI):
            ativacao.ativar_caso(self.root, CASO, por='caso_criado')
            self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertTrue(self.ficha().exists())

    def test_nao_sei_na_primeira_passada_vale_nao(self):
        (self.root / 'casos' / 'beta').mkdir()
        with self.responde(ativacao.NAO_SEI):
            resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual((resumo['ativados'], resumo['em_apagamento']), (2, 0))

    def test_nao_sei_sem_ficha_depois_da_primeira_passada_fecha_como_apagamento_incerto(self):
        with self.responde(ativacao.NAO_SEI):  # antes da primeira passada, tudo como antes do livro
            self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo')
        ativacao.passada_da_subida(self.root, retomado={})
        (self.root / 'casos' / 'gama').mkdir()  # um caso que a passada não viu: sem ficha
        self.assertEqual(ativacao.estado_do_caso(self.root, 'gama')['estado'], 'nao_ativado')
        with self.responde(ativacao.NAO_SEI):
            self.assertEqual(ativacao.estado_do_caso(self.root, 'gama')['estado'], 'apagamento_incerto')
            self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        self.assertIn('apagamento_incerto', ativacao.ESTADOS_QUE_FECHAM)

    def test_a_passada_pergunta_uma_vez_por_todas_as_apuracoes_e_a_ativacao_usa_a_resposta(self):
        """Pedido da Tranca: UMA chamada a ``pendente_dos_casos`` antes do laço (cada pergunta pode ler a lixeira, até cerca de 0,25 s com ela negada no
        Windows). Nem a passada nem a ativação perguntam caso a caso."""
        (self.root / 'casos' / 'beta').mkdir()
        for falso in (self.pendente, self.pendentes):
            falso.stop()
            self.addCleanup(falso.start)
        import apagamento
        todas, uma_a_uma = [], []

        def pendente_dos_casos(root, casos):
            todas.append(sorted(casos))
            return {caso: ativacao.NAO for caso in casos}

        def pendente_do_caso(root, caso):
            uma_a_uma.append(caso)
            return ativacao.NAO
        with mock.patch.object(apagamento, 'pendente_dos_casos', pendente_dos_casos, create=True), \
                mock.patch.object(apagamento, 'pendente_do_caso', pendente_do_caso, create=True):
            resumo = ativacao.passada_da_subida(self.root, retomado={})
        self.assertEqual(resumo['ativados'], 2)
        self.assertEqual(todas, [sorted([CASO, 'beta'])])
        self.assertEqual(uma_a_uma, [])

    def test_o_estado_ve_o_que_falta_antes_de_perguntar(self):
        """O apagamento grava o manifesto antes de tirar qualquer coisa: perguntando depois de ver, o livro que some porque um apagamento começou no
        meio é «em_apagamento», e não «livro_ausente» (que acusa)."""
        import shutil
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        manifestos, ler_ficha = [], ativacao.ler_ficha

        def apagamento_comeca(root, caso):  # enquanto o estado olha: o manifesto primeiro, depois a pasta do livro sai
            manifestos.append(caso)
            shutil.rmtree(self.root / 'casos' / caso / livro.PASTA)
            return ler_ficha(root, caso)
        with mock.patch.object(ativacao, 'ler_ficha', apagamento_comeca), \
                mock.patch.object(ativacao, '_pendente_do_caso', lambda root, caso: ativacao.SIM if manifestos else ativacao.NAO):
            self.assertEqual(ativacao.estado_do_caso(self.root, CASO)['estado'], 'em_apagamento')


class ApagamentoDefinitivoTest(Base):
    def test_o_apagamento_definitivo_leva_a_ficha_e_nao_sobra_temporario(self):
        """A ficha está entre as raízes do apagamento da apuração inteira (``apagamento.DE_APOIO``, da Tranca); o temporário de nome fixo, sem id, não."""
        import apagamento
        ativacao.ativar_caso(self.root, CASO, por='caso_criado')
        escopo = apagamento._escopo(self.root, {'tipo': 'caso', 'caso': CASO, 'id': 'a' * 32})
        self.assertIn(f'casos/.livro/{CASO}.json', escopo['raizes'])
        self.assertFalse(any(ativacao.FICHA_TEMPORARIA in r for r in escopo['raizes']), 'o temporário não tem id: não entra nas raízes')
        (self.root / 'conversas').mkdir(exist_ok=True)


if __name__ == '__main__':
    unittest.main()
