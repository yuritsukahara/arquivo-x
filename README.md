# Arquivo X

Ferramenta local para Windows. Importa texto, fotos, vídeos e contadores do arquivo oficial do X para SQLite. A exclusão é opcional e usa o menu do próprio post em uma janela do Chrome.

## Como usar

1. Instale Python 3.12 ou superior e Google Chrome. Baixe o [arquivo oficial da sua conta](https://help.x.com/pt/managing-your-account/how-to-download-your-x-archive).
2. Abra **Abrir.cmd**, escolha **1** e selecione o ZIP completo. O banco fica em **tweets.sqlite3**, ao lado do programa. A importação pode ser repetida.
3. Escolha **2** para consultar totais e pausas. A tabela `tweets` guarda os textos e contadores. A tabela `midias` guarda os arquivos binários por tweet. Um contador ausente fica vazio.
4. Para excluir, escolha **3** e selecione a última semana (sete dias incluindo hoje), o último mês, o último ano, os últimos X anos, um período personalizado ou todas as datas. O mês e os anos contam a partir do dia correspondente no calendário. O filtro usa a data de publicação no fuso local e inclui os dois dias indicados.
5. Confira o intervalo e o total antes de digitar o perfil indicado. Entre nessa conta no Chrome da ferramenta. Use **Ctrl+C** para interromper e **3 → R** para retomar o mesmo intervalo, mesmo em outro dia. Se já importou seu ZIP em uma versão anterior, importe-o novamente para preencher as datas. Posts sem data ficam fora das exclusões por período.

O programa reconhece reposts simples pela marca do arquivo ou pelo prefixo convencional `RT @conta:`. Uma publicação escrita à mão com esse prefixo também fica de fora. Respostas, citações e posts fixados seguem o mesmo processo dos demais. A fila cobre os posts presentes no ZIP. Mensagens diretas e listas de seguidores ficam fora da importação. O banco e o perfil de login ficam no disco e devem ser tratados como dados privados.

## Contagem e retomada

Antes de apagar, a ferramenta tenta atualizar curtidas, respostas, reposts, citações e visualizações com os números exatos disponíveis no post. A mídia é a cópia do ZIP. Anexos esperados em quantidade insuficiente deixam o tweet com o estado **falta mídia**.

Uma exclusão só entra no total confirmado quando o X responde à ação para o ID correto e a página do post indica que ele deixou de existir. Uma ausência encontrada depois de uma interrupção é registrada separadamente. Se o mesmo post reaparecer ou a confirmação expirar, o programa guarda a pendência e mostra a contagem regressiva. Após uma pausa, verifica o mesmo ID antes de qualquer novo clique. Erros de conta, permissão ou interface interrompem o processo para revisão.

A espera inicial é de 15 minutos e dobra após falhas consecutivas, até 24 horas. Um prazo maior informado pelo X tem prioridade. O prazo fica salvo mesmo que a ferramenta seja fechada. O relatório mostra quantas exclusões foram confirmadas antes de cada pausa e a faixa observada antes dos limites explícitos. Essa é uma medida da sessão, não uma previsão da cota da conta. [Limites publicados pelo X](https://help.x.com/pt/rules-and-policies/x-limits)

## Validação local

Com as dependências de `requirements.txt` instaladas e o Chrome disponível, execute `python -m unittest -v`. Os testes usam arquivos sintéticos, um banco em memória e páginas simuladas no Chrome. A interface do X pode mudar.

Licença [MIT](LICENSE).
