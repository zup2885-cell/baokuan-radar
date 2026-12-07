"""Parse a Douyin fan export using the existing local TzFilm dependency runtime."""
import io
import json
import sys
import zipfile
from openpyxl import load_workbook


def read(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(x.file_size for x in archive.infolist()) > 10_000_000:
            raise ValueError('文件解压后过大')
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        sheet = book.worksheets[0]
        rows = list(sheet.iter_rows(max_row=369, max_col=7, values_only=True))
        expected = ['日期', '总粉丝量', '粉丝净增', '吸粉量', '脱粉量', '回访粉丝量']
        if list(rows[0][:6]) != expected:
            raise ValueError('请选择数据中心「粉丝数据」导出的 Excel，作品数据表不适用')
        result = []
        for row in rows[1:]:
            if all(v is None for v in row):
                continue
            if len(result) >= 366 or row[6] is not None:
                raise ValueError('表格行数或字段不正确')
            day = row[0].strftime('%Y-%m-%d') if hasattr(row[0], 'strftime') else row[0]
            result.append(dict(zip(['day', 'fans', 'net', 'gained', 'lost', 'returning'], [day, *row[1:6]])))
        return result
    finally:
        book.close()


if __name__ == '__main__':
    try:
        print(json.dumps(dict(ok=True, rows=read(sys.stdin.buffer.read(120001))), ensure_ascii=False))
    except Exception as error:
        print(json.dumps(dict(ok=False, error=str(error)), ensure_ascii=False))
        sys.exit(1)
