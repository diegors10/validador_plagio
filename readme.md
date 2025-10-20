Detector de Cópias de Projetos

Este repositório contém um conjunto de scripts e uma interface web para identificar possíveis cópias entre projetos de alunos.
O sistema compara o código‑fonte de cada projeto (fornecido como arquivo .zip) e gera um relatório indicando a porcentagem de similaridade entre cada par de alunos.
Além do modo de linha de comando para gerar relatórios em Excel, incluímos uma aplicação Streamlit com interface gráfica, personalizada com as cores branco e azul, inspirada no estilo Senai, que facilita o upload dos arquivos, visualização dos resultados e geração de gráficos.

📂 Estrutura do projeto
├── detect_copia.py           # Script de linha de comando para detectar cópias
├── streamlit_app.py          # Aplicação web para upload e visualização
├── readme.md                 # Versão minúscula deste documento
├── README_streamlit_app.md   # Documento detalhado da interface Streamlit
├── requirement.txt           # Lista de dependências para instalação
└── ...

🚀 Instalação

Clone o repositório ou copie os arquivos para o seu ambiente local.

Instale o Python 3.8 ou superior.

# 1) Criar o ambiente virtual (escolha um dos comandos conforme seu sistema)


# Windows (PowerShell):
py -m venv .venv
# ou, se 'py' não existir:
python -m venv .venv

# 2) Ativar o ambiente virtual

# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Se o PowerShell bloquear a execução de scripts:
# Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass


Instale as dependências listadas em requirement.txt usando pip (dentro do ambiente virtual ativado, se você criou um):

pip install -r requirement.txt

🧪 Uso via linha de comando

O script detect_copia.py permite comparar os projetos e gerar um arquivo relatorio_copia.xlsx com os resultados.
Coloque todos os arquivos .zip dos alunos em uma pasta e execute o script da seguinte forma:

python detect_copia.py --input pasta_com_zips --output relatorio_copia.xlsx


Opções:

--input: Diretório contendo os arquivos .zip com os projetos.

--output: Caminho do arquivo Excel a ser gerado.

O script descompacta cada .zip, lê arquivos de código (.js, .py, .vue, .jsx, .ts, .html, .css), calcula a similaridade com difflib.SequenceMatcher e produz uma planilha com todos os pares de alunos, a porcentagem de igualdade e uma coluna indicando se há suspeita de cópia (quando a similaridade é superior a 80 %).

🖥️ Interface web com Streamlit

A aplicação streamlit_app.py oferece uma interface gráfica para realizar as mesmas comparações de forma intuitiva.
Para executá‑la:

streamlit run streamlit_app.py


Em seguida, acesse o endereço fornecido (geralmente localhost:8501) no navegador.
Na interface você poderá:

Fazer upload de múltiplos arquivos .zip de projetos.

Visualizar os resultados em uma tabela dinâmica.

Ver um histograma das similaridades.

Baixar o relatório em Excel.

Detalhes adicionais e instruções estão disponíveis no arquivo README_streamlit_app.md.

📦 Dependências principais

As bibliotecas utilizadas neste projeto são:

Streamlit
 – para criar a interface web.

Pandas
 – para manipulação de dados e geração do Excel.

Matplotlib
 – para geração de gráficos.

openpyxl
 / xlsxwriter
 – para escrita de arquivos Excel.

Confira o arquivo requirement.txt para a lista completa.

📜 Licença

Este projeto é disponibilizado sob a licença MIT. Sinta‑se livre para utilizar e modificar conforme necessário.

🤝 Contribuições

Contribuições são bem‑vindas! Se você encontrar algum problema ou tiver sugestões de melhorias, abra uma issue ou envie um pull request.