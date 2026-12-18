"""Códigos estáveis de erro para a interface traduzir; as mensagens em português não mudam."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import erros
from inferencia_api import ErroIA


class CodigosTest(unittest.TestCase):
    def test_mensagens_conhecidas_viram_codigos_e_parametros(self):
        casos = {
            'Sessão expirada ou convite revogado. Abra novamente o link do convite.': ('sessao_expirada', {}),
            'Limite diário de 3 pergunta(s) atingido. Tente novamente amanhã.': ('cota_diaria_esgotada', {'cota': 3}),
            'Já há uma pergunta em andamento para este convite. Aguarde a resposta ou cancele.': ('pergunta_em_andamento', {}),
            'Conversa indisponível para este acesso.': ('conversa_indisponivel', {}),
            'Apuração não liberada para este convite.': ('caso_nao_liberado', {}),
            'Operação não permitida para convidados.': ('operacao_proibida', {}),
            'Requisição vazia ou muito grande.': ('requisicao_invalida', {}),
            'Informe uma pergunta de até 16000 caracteres.': ('pergunta_invalida', {}),
            'Limite diário de uso da instalação atingido. Tente novamente amanhã (UTC).': ('limite_tokens_dia', {}),
            'Esta pergunta já foi concluída e publicada; não há o que retomar.': ('conversa_concluida', {}),
            'A marcação foi alterada em outra janela. Abra Conferir novamente.': ('marcacao_alterada', {}),
            'A etapa revisao publicou a revisão r2_revisao sem chegar a ser registrada como aceita.':
                ('conversa_nao_retomavel', {}),
            'Cursor posterior ao histórico.': ('cursor_posterior', {}),
            'O conteúdo do item mudou desde a conferência. Revise o alcance e confirme novamente.': ('alcance_alterado', {}),
            'Não foi possível apagar tudo (arquivo em uso ou sem permissão).': ('apagamento_incompleto', {}),
            'Apuração não liberada para esta conta.': ('caso_nao_liberado', {}),
            'Caso inexistente; não cadastrar em outro caso automaticamente.': ('caso_inexistente', {}),
            'Selecione uma apuração para os quadros de evidência.': ('quadro_sem_caso', {}),
            'Campos inválidos no pedido do quadro.': ('quadro_campos_invalidos', {}),
            'Registro não encontrado nesta apuração.': ('registro_inexistente', {}),
            'O registro mudou. Atualize antes de salvar; seu formulário foi preservado.': ('registro_mudou', {}),
            'Evidência de outra apuração; vincule somente fontes desta apuração.': ('evidencia_outro_caso', {}),
            'O quadro de hipóteses está sendo salvo em outra janela ou um salvamento foi interrompido.': ('quadro_em_uso', {}),
            'Histórico do registro divergente (estado malformado); nenhuma atualização foi aplicada.':
                ('historico_divergente', {}),
            'Referência a fonte do caderno inválida.': ('referencia_evidencia_invalida', {}),
            'Escolha dois documentos diferentes.': ('documentos_comparacao_invalidos', {}),
            'Contexto deve ter de 0 a 10 linhas.': ('contexto_comparacao_invalido', {}),
            'O conjunto de achados referenciado mudou de identidade.': ('achados_mudaram', {}),
            'Evidência não pertence a esta revisão/caso/rodada.': ('evidencia_fora_da_revisao', {}),
            'Documento sem original congelado nesta rodada.': ('documento_sem_original', {}),
            'D002 não tem texto utilizável nesta rodada; compare no original.':
                ('documento_sem_texto', {'documento': 'D002'}),
            'Célula já registrada (L0001/valor): reenvie-a como está salva, ou omita as linhas; valor e fonte só '
            'mudam por correção com justificativa.': ('tabela_celula_registrada', {'celula': 'L0001/valor'}),
            'Valor inválido em L0002/valor: informe o número como texto, com ponto decimal e sem separador de '
            'milhar (ex.: 8750000.00).': ('tabela_valor_invalido', {'celula': 'L0002/valor'}),
            'Para corrigir uma célula, informe a justificativa (L0001/valor).':
                ('correcao_sem_justificativa', {'celula': 'L0001/valor'}),
            'Cálculo recusado: unidades ou moedas diferentes (moeda BRL; moeda USD); não há conversão automática, '
            'calcule cada grandeza em separado.': ('calculo_unidades_incompativeis', {}),
            'Cálculo recusado: célula sem valor (L0002/valor); preencha a célula ou escolha as células do cálculo.':
                ('calculo_celula_sem_valor', {}),
            'Cálculo recusado: nenhuma célula para a soma.': ('calculo_recusado', {}),
            'Fonte indicada indisponível (evidência 2): Fonte da evidência ausente nesta apuração.':
                ('tabela_fonte_indisponivel', {'evidencia': 2}),
            'Fonte da célula: indique uma evidência vinculada a este item.': ('tabela_fonte_invalida', {}),
            'O quadro de tabelas de apuração está sendo salvo em outra janela ou um salvamento foi interrompido.':
                ('quadro_em_uso', {}),
            'O arquivo X está em execução em outro processo.': ('erro', {}),  # anchored patterns only
        }
        for mensagem, esperado in casos.items():
            with self.subTest(mensagem=mensagem):
                self.assertEqual(erros.codigo_de(mensagem), esperado)

    def test_desconhecida_vira_erro_e_erro_ia_usa_o_proprio_codigo(self):
        self.assertEqual(erros.codigo_de('Algo inesperado.'), ('erro', {}))
        import json
        try:
            json.loads('{quebrado')
        except json.JSONDecodeError as exc:
            self.assertEqual(erros.codigo_de(str(exc), exc), ('json_invalido', {}))
        self.assertEqual(erros.codigo_de('Falha remota.', ErroIA('Falha remota.', codigo='conexao')), ('ia_conexao', {}))
        self.assertEqual(erros.codigo_de('Chave de API ausente: cole a chave.', ErroIA('x', codigo='autenticacao')),
                         ('chave_ausente', {}))

    def test_a_falha_interna_tem_codigo_e_a_referencia_chega_inteira(self):
        from unittest import mock
        import interface_pesquisa
        # a reference of digits only would reach the screen as a number, without its leading zeros: another is drawn
        with mock.patch.object(interface_pesquisa.secrets, 'token_hex', side_effect=['01234567', '0a1b2c3d']), \
                mock.patch('sys.stderr'):
            mensagem = interface_pesquisa.falha_interna('inventario', OSError('x'))
        self.assertEqual(erros.codigo_de(mensagem), ('falha_interna', {'ref': '0a1b2c3d'}))

    def test_codigos_sao_unicos_e_estaveis(self):
        nomes = [codigo for codigo, _ in erros.PADROES]
        self.assertEqual(len(nomes), len(set(nomes)))
        self.assertTrue(all(n.replace('_', '').isalnum() and n == n.lower() for n in nomes))


class CodigosDoDossieTest(unittest.TestCase):
    def test_gerar_entregar_e_tarjar_tem_codigo_para_a_tela_traduzir(self):
        casos = {
            'O dossiê não foi gerado: o original de D004 não é mais o arquivo recebido. Avise o dono da redação.': ('dossie_original_mudou', {'documento': 'D004'}),
            'Este texto já tem 50 gerações do dossiê, o limite. Use a mais recente, ou peça ao dono da redação para arquivar a apuração.': ('dossie_limite_de_geracoes', {'limite': 50}),
            'O arquivo desta geração mudou ou não está acessível: gere o dossiê de novo. Nada foi entregue.': ('dossie_arquivo_mudou', {}),
            'Um documento citado nesta geração passou a ser fonte protegida depois dela. O pacote, o JSON e o PDF não são mais entregues: gere o dossiê de novo.': ('dossie_geracao_retirada', {}),
            'A versão de entrega não foi gerada. Registre a publicação para gerar a versão de entrega.': ('dossie_entrega_nao_gerada', {}),
            'Para quem vai: informe texto válido, até 200 caracteres.': ('dossie_destinatario_invalido', {}),
            'Autor da geração: informe texto válido, até 120 caracteres.': ('dossie_autor_invalido', {}),
            'Diga o motivo de desfazer a tarja.': ('tarja_motivo_obrigatorio', {}),
            'Informe o termo a tarjar, com 3 a 200 caracteres.': ('tarja_termo_invalido', {'minimo': 3, 'maximo': 200}),
            'Este termo já está tarjado.': ('tarja_termo_repetido', {}),
            'A proteção de fonte não se retira nesta versão.': ('protecao_nao_se_retira', {}),
            'Este texto já tem a publicação registrada: registre a correção publicada em vez de uma publicação nova.': ('publicacao_ja_registrada', {}),
            'O texto corrigido é igual ao publicado.': ('publicacao_correcao_igual', {}),
            'Este documento já tem a origem registrada: corrija o registro dele em vez de criar outro.': ('origem_ja_registrada', {}),
            'Nada mudou na origem.': ('origem_nada_mudou', {}),
            'Origem incompleta: falta baixado_em.': ('origem_incompleta', {}),
            'Este trecho já foi conferido no original.': ('ocr_ja_conferido', {}),
            'Autor da conferência: informe texto válido, até 120 caracteres.': ('ocr_autor_invalido', {}),
            'Esta diligência já tem o registro do outro lado: corrija o registro dela em vez de criar outro.': ('outro_lado_ja_registrado', {}),
            'Nada mudou no registro do outro lado.': ('outro_lado_nada_mudou', {}),
            'Uma resposta registrada não se apaga: registre a resposta corrigida.': ('outro_lado_resposta_nao_se_apaga', {}),
            'A resposta não pode ter chegado antes do contato (20/11/2026): confira a data.': ('outro_lado_resposta_antes_do_contato', {'data': '20/11/2026'}),
            '"Sem resposta até" não pode ser antes do contato (20/11/2026): confira a data.': ('outro_lado_sem_resposta_antes_do_contato', {'data': '20/11/2026'}),
            'A diligência indicada não é do tipo "Outro lado".': ('outro_lado_diligencia_de_outro_tipo', {}),
        }
        for mensagem, esperado in casos.items():
            with self.subTest(mensagem=mensagem[:50]):
                self.assertEqual(erros.codigo_de(mensagem), esperado)


class CodigosDaExportacaoTest(unittest.TestCase):
    def test_a_apuracao_inteira_tem_codigo_para_a_tela_traduzir(self):
        import exportar_caso  # as frases do servidor (PROD-08), lidas do próprio módulo para não se desencontrarem
        casos = {
            exportar_caso.GRANDE: ('apuracao_inteira_grande_demais', {'limite': 512}),
            exportar_caso.MUDOU: ('apuracao_inteira_mudou', {}),
            exportar_caso.NAO_MONTOU: ('apuracao_inteira_nao_montada', {}),
            'Campos inválidos no pedido da exportação da apuração.': ('apuracao_inteira_campos_invalidos', {}),
            exportar_caso.SEM_VAGA: ('apuracao_inteira_sem_vaga', {'limite': exportar_caso.VAGAS}),
        }
        for mensagem, esperado in casos.items():
            with self.subTest(mensagem=mensagem[:50]):
                self.assertEqual(erros.codigo_de(mensagem), esperado)


class CodigoDaApuracaoEmCadastroTest(unittest.TestCase):
    def test_a_apuracao_ainda_sendo_criada_tem_codigo_e_traducao(self):
        from cadastrar_documentos import EmCadastro  # a frase do servidor, lida do próprio módulo para não se desencontrar
        mensagem = str(EmCadastro({'lote': '0' * 32}))
        self.assertEqual(erros.codigo_de(mensagem, EmCadastro({})), ('apuracao_em_cadastro', {}))
        # não se confunde com a apuração que não existe, que tem o código e a tradução dela
        self.assertEqual(erros.codigo_de('Apuração não encontrada.'), ('apuracao_inexistente', {}))
        traducoes = (Path(__file__).resolve().parents[1] / 'interface' / 'i18n_en.js').read_text(encoding='utf-8')
        for codigo in ('apuracao_em_cadastro', 'apuracao_inexistente'):
            self.assertRegex(traducoes, rf'(?m)^    {codigo}: "', codigo)


class CodigoDosDocumentosEmProcessamentoTest(unittest.TestCase):
    def test_a_pergunta_com_documentos_em_leitura_tem_codigo_e_traducao(self):
        from codex_apuracao import EM_PROCESSAMENTO  # a frase da recusa, lida do próprio módulo para não se desencontrar
        self.assertEqual(erros.codigo_de(EM_PROCESSAMENTO, ValueError(EM_PROCESSAMENTO)), ('documentos_em_processamento', {}))
        # não se confunde com a leitura que impede mover a apuração para a lixeira, que tem o código dela
        self.assertEqual(erros.codigo_de('Há arquivos desta apuração ainda sendo lidos.'), ('leitura_em_andamento', {}))
        traducoes = (Path(__file__).resolve().parents[1] / 'interface' / 'i18n_en.js').read_text(encoding='utf-8')
        self.assertRegex(traducoes, r'(?m)^    documentos_em_processamento: "')


if __name__ == '__main__':
    unittest.main()
