# Plano de Testes do Sistema de Detecção de Plágio

## 1. Introdução

Este documento descreve o plano de testes para o sistema de detecção de plágio, focado em validar a precisão da detecção, a robustez do processamento de arquivos e a funcionalidade da interface do usuário. O objetivo é garantir que o sistema identifique corretamente o plágio em diferentes cenários e forneça evidências claras para comprovação.

## 2. Escopo do Teste

O escopo deste plano de testes abrange as seguintes funcionalidades:

*   **Processamento de arquivos ZIP**: Upload, extração e filtragem de arquivos de código-fonte.
*   **Normalização de código**: Remoção de comentários e espaços em branco excessivos.
*   **Geração de Shingles e Assinaturas**: Correta criação de n-gramas e assinaturas de projeto.
*   **Cálculo de Similaridade e Confiança**: Precisão dos algoritmos de Jaccard e Confidence Score.
*   **Geração de Evidências**: Identificação e apresentação dos trechos de código plagiados.
*   **Interface do Usuário (Streamlit)**: Funcionalidade dos botões, barras de progresso, exibição de resultados e download de relatórios (TXT, PDF, Excel).

## 3. Metodologia de Teste

Será utilizada uma abordagem de **teste de caixa branca** para verificar a lógica interna do sistema e **teste de caixa preta** para validar a experiência do usuário e a funcionalidade geral.

## 4. Casos de Teste

Serão criados arquivos ZIP de exemplo para cobrir os seguintes cenários:

### 4.1. Cenário 1: Ausência de Plágio

*   **Descrição**: Dois ou mais projetos completamente distintos, sem qualquer similaridade de código.
*   **Resultado Esperado**: Similaridade e confiança baixas (próximas de 0%). Indício de compartilhamento: "✅ Sem indício".

### 4.2. Cenário 2: Cópia Direta

*   **Descrição**: Dois projetos idênticos ou com uma cópia substancial de um para o outro.
*   **Resultado Esperado**: Similaridade e confiança altas (próximas de 100%). Indício de compartilhamento: "🚨 Provável". Evidências claras dos trechos copiados.

### 4.3. Cenário 3: Cópia Parcial

*   **Descrição**: Um projeto contém seções de código copiadas de outro, mas com outras partes originais.
*   **Resultado Esperado**: Similaridade e confiança moderadas a altas, dependendo da extensão da cópia. Indício de compartilhamento: "🚨 Provável" se o limiar for atingido. Evidências dos trechos copiados.

### 4.4. Cenário 4: Cópia Obfuscada (Normalização)

*   **Descrição**: Um projeto é uma cópia de outro, mas com modificações como remoção/adição de comentários, mudanças de espaçamento, renomeação de variáveis simples (se a normalização for avançada o suficiente para isso).
*   **Resultado Esperado**: Similaridade e confiança altas, apesar das modificações superficiais, devido à normalização de código. Indício de compartilhamento: "🚨 Provável". Evidências dos trechos copiados (após normalização).

### 4.5. Cenário 5: Múltiplos Projetos

*   **Descrição**: Vários projetos (e.g., 5-10 ZIPs) enviados simultaneamente para testar o desempenho e a comparação de pares.
*   **Resultado Esperado**: Processamento de todos os pares, exibição correta da tabela de resultados e evidências para todos os pares suspeitos.

### 4.6. Cenário 6: Arquivos Inválidos/Vazios

*   **Descrição**: Upload de arquivos ZIP vazios, ZIPs com arquivos não-código, ou arquivos de código vazios.
*   **Resultado Esperado**: O sistema deve lidar com esses casos sem falhar, ignorando arquivos inválidos e processando os válidos. Mensagens de log apropriadas.

## 5. Passos de Teste

Para cada cenário, os seguintes passos serão executados:

1.  Preparar os arquivos ZIP de teste conforme o cenário.
2.  Abrir a aplicação Streamlit.
3.  Fazer o upload dos arquivos ZIP na barra lateral.
4.  Clicar no botão "▶️ Iniciar".
5.  Monitorar as barras de progresso e os logs.
6.  Verificar a tabela de resultados para similaridade, confiança e indício de compartilhamento.
7.  Para pares com "🚨 Provável", expandir a seção de evidências e verificar os trechos de código exibidos.
8.  Testar os botões de download (TXT, PDF, Excel) para garantir que os relatórios sejam gerados corretamente e contenham as informações esperadas.
9.  Clicar em "🧹 Limpar" e "🔁 Forçar limpar cache + recarregar CSS" para verificar o reset do estado.

## 6. Critérios de Aprovação

O sistema será considerado aprovado se:

*   Todos os casos de teste resultarem nos resultados esperados.
*   Nenhum erro crítico ou falha da aplicação for observado durante o uso.
*   A interface do usuário for responsiva e intuitiva.
*   Os relatórios de evidências forem gerados corretamente e forem compreensíveis.
*   A normalização de código contribuir para a detecção de plágio ofuscado.

## 7. Ferramentas de Teste

*   **Streamlit**: Para a execução da aplicação.
*   **Python**: Para criar scripts de geração de dados de teste, se necessário.
*   **Navegador Web**: Para interagir com a interface do Streamlit.
*   **Editor de Texto/IDE**: Para inspecionar os arquivos de código-fonte e os relatórios gerados.


