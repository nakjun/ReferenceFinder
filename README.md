# Reference Bot

키워드 또는 문장을 입력하면 `target_list.md`에 적힌 저널/컨퍼런스에서 관련 논문을 찾고, DOI와 citation 정보를 검증한 뒤 BibTeX 형태로 정리해 주는 Python 프로그램입니다.

## 주요 기능

- `target_list.md`에서 검색 대상 저널/컨퍼런스명을 읽습니다.
- 입력한 키워드 또는 문장과 관련 있는 논문을 Crossref에서 검색합니다.
- DOI가 실제로 조회되는 논문인지 Crossref로 검증합니다.
- citation 수를 Crossref와 OpenAlex 기준으로 확인합니다.
- 저널/컨퍼런스명이 `target_list.md`의 대상과 충분히 일치하는 논문만 저장합니다.
- 결과를 BibTeX 코드 블록으로 Markdown 파일에 저장합니다.
- 결과는 입력 키워드별 폴더에 자동 저장됩니다.
- 논문 연도 기준으로 3개 카테고리 파일을 생성합니다.

## 출력 구조

예를 들어 아래처럼 실행하면:

```powershell
python reference_finder.py "machine learning"
```

다음 폴더가 생성됩니다.

```text
search_result_machine_learning/
```

폴더 안에는 아래 3개 파일이 저장됩니다.

- `search_result_bible.md`: 2020년 이전이면서 citation 500 이상인 bible급 논문
- `search_result_recent.md`: 2020년부터 2023년까지의 비교적 최신 논문
- `search_result_sota.md`: 2024년 이후 SOTA 후보 논문

각 Markdown 파일에는 논문 제목, 저널/컨퍼런스명, 연도, 저자, DOI, citation 수, 검증 출처, BibTeX가 포함됩니다.

## 사용법

먼저 `target_list.md`에 검색하고 싶은 저널/컨퍼런스명을 한 줄에 하나씩 작성합니다.

```markdown
- Nature
- Science
- IEEE Transactions on Pattern Analysis and Machine Intelligence
- CVPR
- ICML
- NeurIPS
```

기본 실행:

```powershell
python reference_finder.py "retrieval augmented generation"
```

문장으로도 검색할 수 있습니다.

```powershell
python reference_finder.py "medical image segmentation with diffusion models"
```

## 주요 옵션

최소 citation 수를 지정합니다.

```powershell
python reference_finder.py "large language model evaluation" --min-citations 10
```

저널/컨퍼런스별로 저장할 최대 논문 수를 조정합니다.

```powershell
python reference_finder.py "diffusion models" --per-venue 3
```

각 카테고리 파일에 저장할 최대 논문 수를 조정합니다.

```powershell
python reference_finder.py "graph neural networks" --max-results 20
```

출력 폴더를 직접 지정할 수도 있습니다.

```powershell
python reference_finder.py "machine learning" --output-dir my_results
```

Crossref에서 저널/컨퍼런스별로 확인할 후보 논문 수를 늘립니다.

```powershell
python reference_finder.py "vision transformer" --rows 50
```

## 검증 기준

논문은 아래 조건을 만족해야 저장됩니다.

- DOI가 있어야 합니다.
- DOI가 Crossref에서 실제로 조회되어야 합니다.
- Crossref type이 `journal-article` 또는 `proceedings-article`이어야 합니다.
- 논문의 venue명이 `target_list.md`의 저널/컨퍼런스명과 충분히 일치해야 합니다.
- Crossref 또는 OpenAlex에서 확인한 citation 수가 `--min-citations` 이상이어야 합니다.
- `search_result_bible.md`에 들어가는 2020년 이전 논문은 citation 500 이상이어야 합니다.
- 출판 연도가 확인되어야 카테고리 파일에 포함됩니다.

## 파일 설명

- `reference_finder.py`: 논문 검색, 검증, BibTeX 저장을 수행하는 메인 프로그램
- `target_list.md`: 검색 대상 저널/컨퍼런스 목록
- `search_result_{입력키워드}/`: 실행 결과가 저장되는 폴더

## 참고

SOTA 파일이 비어 있다면 2024년 이후 논문이 검색되지 않았거나, DOI/citation/venue 검증 기준을 통과한 논문이 없다는 뜻입니다. 이 경우 `--rows`를 늘리거나 `--min-citations`를 낮춰 다시 실행해 볼 수 있습니다.
