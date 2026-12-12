"""Desempenho com caso real (Maestro, 27/11): a conferência das entradas congeladas de uma rodada vale por pedido.

Um evidencia-buscar refazia o hash de todas as entradas da rodada a cada evidência (86 s no caso Alfa). Agora, dentro
de um pedido (``comum.pedido``, aberto por ``rotas_evidencia.executar``), cada conferência é feita uma vez, e o hash
de um arquivo é reaproveitado enquanto ele mantém a identidade (caminho, tamanho, mtime_ns, ctime_ns, inode). Aqui a
garantia que não pode mudar: o arquivo alterado continua recusado no pedido seguinte, também quando a escrita é
por mmap (B1 da Coruja sobre 7f05beb: no NTFS ela não muda tamanho, mtime, ctime nem inode; B2: no Linux, a segunda
escrita por mmap na mesma página, antes do writeback, não muda o ctime). Por isso o hash só é reaproveitado dentro
do pedido, nos dois sistemas (P52 do dono: conferir sempre). Dados sintéticos (``fixture_achados``).
"""
import mmap
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_achados import Ambiente  # noqa: E402
import comum  # noqa: E402
from registros_achados import carregar  # noqa: E402
import rotas_evidencia  # noqa: E402
import seletor_evidencia  # noqa: E402

PEDIDO = {'caso': 'alpha', 'origem': 'ia', 'texto': '', 'limite': 50}


class ConferenciaPorPedidoTest(unittest.TestCase):
    def setUp(self):
        self.env, _ = Ambiente.copia_completa()
        self.addCleanup(self.env.cleanup)
        self.root = self.env.root
        # The files of a real case are old; a file written in the last seconds never has its hash kept.
        antes = time.time() - 3600
        for path in self.root.rglob('*'):
            if path.is_file():
                os.utime(path, (antes, antes))
        self.run_dir = self.env.run()
        data, _ = carregar(self.root, 'alpha', 'R001', 'r2')
        textual = [e for e in data['evidencias'] if e['fonte_textual']]
        self.assertTrue(textual)
        self.fonte = self.run_dir / textual[0]['fonte_textual']
        self.banco = self.run_dir / 'indice/v1/apuracao.sqlite'
        self.assertTrue(self.fonte.is_file() and self.banco.is_file())

    def buscar(self):
        return rotas_evidencia.executar(self.root, 'evidencia-buscar', dict(PEDIDO))

    def carregar_num_pedido(self):
        with comum.pedido():
            return carregar(self.root, 'alpha', 'R001', 'r2')

    def test_mesma_resposta_com_e_sem_o_pedido(self):
        dentro_do_pedido = self.buscar()
        self.assertTrue(dentro_do_pedido['resultados'])
        self.assertEqual(dentro_do_pedido, seletor_evidencia.buscar(self.root, 'alpha', dict(PEDIDO)))

    def test_cada_arquivo_tem_o_hash_feito_uma_vez(self):
        chamadas = []
        original = comum._hash_do_arquivo

        def contar(path):
            chamadas.append(os.fspath(path))
            return original(path)
        with patch('comum._hash_do_arquivo', side_effect=contar):
            self.buscar()
            primeiro = list(chamadas)
            self.buscar()
        self.assertTrue(primeiro)
        self.assertEqual(len(primeiro), len(set(primeiro)))  # once per file in the first request
        segundo = chamadas[len(primeiro):]
        self.assertEqual(sorted(segundo), sorted(primeiro))  # each file again, once per request (P52)

    def test_fonte_alterada_continua_recusada(self):
        self.buscar()
        with self.fonte.open('ab') as stream:  # another size
            stream.write(b' ')
        with self.assertRaisesRegex(ValueError, 'hash divergente'):
            self.carregar_num_pedido()
        self.assertEqual(self.buscar()['analises'], [])  # the round no longer loads: it offers nothing

    def test_fonte_alterada_com_o_mesmo_tamanho_continua_recusada(self):
        self.buscar()
        conteudo = self.fonte.read_bytes()
        self.fonte.write_bytes(bytes([conteudo[0] ^ 1]) + conteudo[1:])  # same size, new mtime
        with self.assertRaisesRegex(ValueError, 'hash divergente'):
            self.carregar_num_pedido()

    def test_mtime_reposto_a_mao_continua_recusado(self):
        # The hash is not kept between requests (P52).
        self.buscar()
        info = self.fonte.stat()
        conteudo = self.fonte.read_bytes()
        self.fonte.write_bytes(bytes([conteudo[0] ^ 1]) + conteudo[1:])
        os.utime(self.fonte, ns=(info.st_atime_ns, info.st_mtime_ns))  # the ctime still changes
        with self.assertRaisesRegex(ValueError, 'hash divergente'):
            self.carregar_num_pedido()

    def test_banco_do_indice_alterado_continua_recusado(self):
        self.buscar()
        with self.banco.open('ab') as stream:
            stream.write(b'\0')
        with self.assertRaisesRegex(ValueError, 'Hash do banco divergente'):
            self.carregar_num_pedido()

    def test_escrita_por_mmap_entre_dois_pedidos_continua_recusada(self):
        """B1 da Coruja: no NTFS a escrita por mmap não muda tamanho, mtime, ctime nem inode."""
        self.buscar()
        antes = self.fonte.stat()
        with self.fonte.open('r+b') as stream, mmap.mmap(stream.fileno(), 0) as mapa:
            mapa[0] = mapa[0] ^ 1
            mapa.flush()
        if os.name == 'nt':  # the premise of B1, where it holds
            depois = self.fonte.stat()
            self.assertEqual((depois.st_size, depois.st_mtime_ns), (antes.st_size, antes.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, 'hash divergente'):
            self.carregar_num_pedido()
        self.assertEqual(self.buscar()['analises'], [])

    def test_segunda_escrita_por_mmap_na_mesma_pagina_continua_recusada(self):
        """B2 da Coruja (a sequência de sondas/linux_mmap.py): um pedido, uma escrita por mmap, outro pedido, uma
        segunda escrita na mesma página com o mapa ainda aberto (antes do writeback, no Linux o ctime não muda), e o
        pedido seguinte ainda recusa."""
        self.buscar()
        with self.fonte.open('r+b') as stream, mmap.mmap(stream.fileno(), 0) as mapa:
            mapa[0] = mapa[0] ^ 1
            mapa.flush()
            with self.assertRaisesRegex(ValueError, 'hash divergente'):
                self.carregar_num_pedido()
            mapa[1] = mapa[1] ^ 1  # same page, no flush
            with self.assertRaisesRegex(ValueError, 'hash divergente'):
                self.carregar_num_pedido()
            mapa[0] = mapa[0] ^ 1  # first byte back: the content still differs in the second one
            with self.assertRaisesRegex(ValueError, 'hash divergente'):
                self.carregar_num_pedido()
            mapa[1] = mapa[1] ^ 1  # original content again, through the same map
            mapa.flush()
        self.carregar_num_pedido()  # identical bytes are accepted again

    def test_nenhum_hash_fica_para_o_pedido_seguinte(self):
        self.assertFalse(hasattr(comum, '_HASHES'))
        chamadas = []
        original = comum._hash_do_arquivo
        with patch('comum._hash_do_arquivo', side_effect=lambda p: chamadas.append(1) or original(p)):
            for _ in range(2):
                with comum.pedido():
                    comum.sha256(self.fonte)
        self.assertEqual(len(chamadas), 2)

    def test_dentro_do_pedido_cada_arquivo_e_lido_uma_vez_tambem_no_windows(self):
        chamadas = []
        original = comum._hash_do_arquivo
        with patch('comum._hash_do_arquivo', side_effect=lambda p: chamadas.append(os.fspath(p)) or original(p)):
            with comum.pedido():
                comum.sha256(self.fonte)
                comum.sha256(self.fonte)
        self.assertEqual(len(chamadas), 1)

    def test_arquivo_recente_nao_tem_o_hash_guardado(self):
        novo = self.root / 'recente.txt'
        novo.write_bytes(b'abc')
        with comum.pedido():
            primeiro = comum.sha256(novo)
            novo.write_bytes(b'abd')  # same size, possibly the same mtime tick
            segundo = comum.sha256(novo)
        self.assertNotEqual(primeiro, segundo)

    def test_fora_do_pedido_nada_e_lembrado(self):
        self.assertIsNone(comum.memo('dentro'))
        self.assertIsNone(comum.memo('hashes'))

    def test_caminho_fora_continua_recusado_no_pedido(self):
        with comum.pedido():
            comum.dentro(self.root, 'execucoes')
            for ruim in ('../fora', '/abs', ''):
                with self.assertRaises(ValueError):
                    comum.dentro(self.root, ruim)


    def test_uma_conexao_do_indice_por_rodada_e_fechada_ao_fim_do_pedido(self):
        import sqlite3
        abertas = []
        original = sqlite3.connect

        def conectar(*args, **kwargs):
            con = original(*args, **kwargs)
            abertas.append(con)
            return con
        with patch('indice_sqlite.sqlite3.connect', side_effect=conectar):
            self.buscar()
        self.assertEqual(len(abertas), 1)  # one round, one index: one connection for every evidence
        with self.assertRaises(sqlite3.ProgrammingError):
            abertas[0].execute('SELECT 1')  # closed when the request ended
        # Outside a request each reading opens and closes its own, as before.
        abertas.clear()
        with patch('indice_sqlite.sqlite3.connect', side_effect=conectar):
            carregar(self.root, 'alpha', 'R001', 'r2')
        self.assertGreater(len(abertas), 1)

    def test_esquema_guardado_pelo_conteudo_e_o_resto_conferido_sempre(self):
        import registros_achados
        registros_achados._ESQUEMAS_CONFERIDOS.clear()  # the fixture's content repeats across tests
        chamadas = []
        original = registros_achados.validar_esquema
        with patch('registros_achados.validar_esquema', side_effect=lambda *a: chamadas.append(1) or original(*a)):
            self.carregar_num_pedido()
            primeiro = len(chamadas)
            self.carregar_num_pedido()
        self.assertTrue(primeiro)
        self.assertEqual(len(chamadas), primeiro)  # same bytes: the schema is not checked again
        # The rest of the validation still runs: a source changed is refused although the schema was kept.
        with self.fonte.open('ab') as stream:
            stream.write(b' ')
        with self.assertRaisesRegex(ValueError, 'hash divergente'):
            self.carregar_num_pedido()

    def test_registros_lidos_uma_vez_hash_e_json_dos_mesmos_bytes(self):
        registros = self.run_dir / 'saidas/achados/revisoes/r2/registros.json'
        conteudo = registros.read_bytes()
        registros.write_bytes(conteudo.replace(b'"revisao"', b'"revisao" ', 1))  # same JSON, other bytes
        with self.assertRaisesRegex(ValueError, 'hash divergente: registros.json'):
            self.carregar_num_pedido()
        registros.write_bytes(conteudo)
        self.carregar_num_pedido()


    def test_esquema_alterado_com_o_servidor_aberto_confere_tudo_de_novo(self):
        """N1 da Coruja sobre 7ea0851: a chave do esquema guardado leva também o hash do ACHADOS.schema.json."""
        import registros_achados
        registros_achados._ESQUEMAS_CONFERIDOS.clear()
        self.carregar_num_pedido()
        outro = self.root / 'ACHADOS.schema.json'
        outro.write_bytes(registros_achados.SCHEMA.read_bytes() + b'\n')  # same schema, other bytes
        chamadas = []
        original = registros_achados.validar_esquema
        with patch('registros_achados.SCHEMA', outro), \
                patch('registros_achados.validar_esquema', side_effect=lambda *a: chamadas.append(1) or original(*a)):
            self.carregar_num_pedido()
            self.assertTrue(chamadas)
            antes = len(chamadas)
            self.carregar_num_pedido()
            self.assertEqual(len(chamadas), antes)  # kept again, now under the new schema's hash

    def test_nenhum_chamador_muda_o_resultado_guardado(self):
        """N2 da Coruja sobre 7ea0851: o resultado guardado de conferir_evidencia volta em cópia rasa. O contrato
        (quem o recebe dentro do pedido não o muda) é conferido aqui, pelos fluxos que o usam: ao fim de cada um, cada
        resultado guardado é igual ao que foi calculado. Cobre só estes cinco fluxos: um chamador novo que receba o resultado
        guardado precisa entrar na lista para ser conferido."""
        import copy as copia
        import comparacao_processos  # noqa: F401  (imported so its flows below are the real ones)
        import hipoteses
        import registros_achados
        calculados = {}
        original = registros_achados._conferir_evidencia

        def calcular(*args):
            result = original(*args)
            calculados[id(result)] = (result, copia.deepcopy(result))
            return result
        r2 = carregar(self.root, 'alpha', 'R001', 'r2')[1]['registros_sha256']
        ref = {'tipo': 'ia', 'caso_id': 'alpha', 'rodada': 'R001', 'revisao': 'r2', 'registros_sha256': r2,
               'evidencia_id': 'E001'}
        hipotese = {'caso': 'alpha', 'requisicao_id': 'a' * 32, 'autor': 'Ana Lima', 'enunciado': 'Hipótese sintética.',
                    'evidencias': [{'referencia': ref, 'achado_id': 'A001', 'papel': 'suporte', 'suporte': 'sustentado',
                                    'natureza': 'alegacao_atribuida', 'justificativa': 'Vínculo sintético.'}]}
        fluxos = [lambda: seletor_evidencia.buscar(self.root, 'alpha', dict(PEDIDO)),
                  lambda: hipoteses.salvar(self.root, dict(hipotese)),
                  lambda: hipoteses.quadro(self.root, 'alpha'),
                  lambda: rotas_evidencia.executar(self.root, 'comparar-evidencias',
                                                    {'caso': 'alpha', 'a': ref, 'b': {**ref, 'evidencia_id': 'E002'}}),
                  lambda: carregar(self.root, 'alpha', 'R001', 'r2')]
        with patch('registros_achados._conferir_evidencia', side_effect=calcular):
            for fluxo in fluxos:
                calculados.clear()
                with comum.pedido():
                    fluxo()
                    guardados = comum.memo('evidencias_conferidas')
                    self.assertTrue(guardados)
                    for valor in guardados.values():
                        guardado, intacto = calculados[id(valor)]
                        self.assertEqual(guardado, intacto)
        # The test itself catches a caller that changes the context it received.
        with patch('registros_achados._conferir_evidencia', side_effect=calcular), comum.pedido():
            calculados.clear()
            item = carregar(self.root, 'alpha', 'R001', 'r2')[0]['evidencias'][0]
            recebido = registros_achados.conferir_evidencia(self.root, 'alpha', 'R001', item)
            recebido['contexto'][0]['texto'] = 'mudado por um chamador'
            valor = next(v for v in comum.memo('evidencias_conferidas').values() if v['evidencia']['id'] == item['id'])
            guardado, intacto = calculados[id(valor)]
            self.assertNotEqual(guardado, intacto)


    def test_fonte_alterada_durante_a_publicacao_e_recusada_na_validacao_depois_de_gravar(self):
        """B1 da Coruja sobre 67cbbbc: o espião altera a fonte textual de uma evidência entre a primeira validação e a
        segunda (a que roda depois de gravar a revisão). A publicação tem de recusar e não deixar revisão nova."""
        import copy as copia
        import registros_achados
        data, manifest = carregar(self.root, 'alpha', 'R001', 'r2')
        nova = copia.deepcopy(data)
        nova.update(revisao='r3', anterior={'revisao': 'r2', 'registros_sha256': manifest['registros_sha256']})
        original = registros_achados.escrever_json

        def espiao(path, value, *args, **kwargs):  # passes on what the product sends (raiz= since 2330b0b6)
            original(path, value, *args, **kwargs)
            if Path(path).name == 'manifesto.json' and '.publicacao_' in str(path):
                with self.fonte.open('ab') as stream:  # after the first validation, before the second
                    stream.write(b' ')
        with patch('registros_achados.escrever_json', side_effect=espiao):
            with self.assertRaisesRegex(ValueError, 'hash divergente'):
                registros_achados.publicar(self.root, 'alpha', 'R001', nova)
        self.assertFalse((self.run_dir / 'saidas/achados/revisoes/r3').exists())


if __name__ == '__main__':
    unittest.main()
