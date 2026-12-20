from io import BytesIO
from xml.sax.saxutils import escape

import xlsxwriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, Table, TableStyle


def heading(page):
    return 'RIWAYAT PRODUKSI   /   JANGAN PRODUKSI ULANG' if page['history'] else 'CHECKLIST PRODUKSI   /   PEMBAGIAN WADAH'


def foot(page):
    return 'Panduan awal saat cetak. BUFF = PROD - toko - SO. Cek kembali alokasi final di Packing.'


def pdf_file(pages, stamp):
    buffer = BytesIO()
    width,height = landscape(A4)
    c = Canvas(buffer,pagesize=(width,height))
    c.setTitle('Checklist Produksi')
    ink,green,pale = '#172F35','#155E56','#DBF1E9'
    for page in pages:
        header = page['header']
        stores = len(header)-9
        widths = [22,186,43,40,39]+[(width-48-330-142)/stores]*stores+[36,40,40,26] if stores else [22,186,43,40,39,36,40,40,26]
        font = min(8.5,min(widths[5:-4] or [40])/5)
        style = ParagraphStyle('sku',fontName='Helvetica',fontSize=9,leading=11,textColor=colors.HexColor(ink))
        blocks = []
        for row in page['rows']:
            item,ref = row[1].split('\n',1)
            product = Paragraph('<b>'+escape(item)+'</b><br/><font size="7" color="#425D64">'+escape(ref)+'</font>',style)
            values = [row[0],product]+[('-' if q==0 else str(q).replace('.',',')) for q in row[2:]]
            table = Table([values],colWidths=widths,minRowHeights=[34])
            table.setStyle(TableStyle([
                ('GRID',(0,0),(-1,-1),0.55,colors.HexColor('#718487')),
                ('BACKGROUND',(-3,0),(-3,0),colors.HexColor(pale)),
                ('ALIGN',(0,0),(-1,-1),'CENTER'),('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                ('FONTNAME',(0,0),(-1,-1),'Helvetica'),('FONTSIZE',(0,0),(-1,-1),10),
                ('FONTNAME',(2,0),(2,0),'Helvetica-Bold'),('FONTNAME',(-4,0),(-3,0),'Helvetica-Bold'),
                ('LEFTPADDING',(0,0),(-1,-1),3),('RIGHTPADDING',(0,0),(-1,-1),3)]))
            _,h=table.wrap(width-48,height)
            if not blocks or sum(x[1] for x in blocks[-1])+h > height-200:
                blocks.append([])
            blocks[-1].append((table,h))
        for no,block in enumerate(blocks,1):
            c.setFillColor(ink)
            c.setFont('Helvetica-Bold',15)
            c.drawString(24,height-36,heading(page))
            c.setFont('Helvetica',9)
            c.drawRightString(width-24,height-35,f"{stamp}    /    Rev {page['version']}    /    {no} dari {len(blocks)}")
            c.setFont('Helvetica-Bold',12)
            c.drawString(24,height-59,page['title'])
            c.setFillColor(green)
            c.rect(24,height-98,width-48,24,stroke=0,fill=1)
            c.setFillColor(colors.white)
            c.setFont('Helvetica-Bold',font)
            x=24
            for label,w in zip(header,widths):
                c.drawCentredString(x+w/2,height-89,label)
                x+=w
            y=height-98
            for table,h in block:
                y-=h
                table.drawOn(c,24,y)
                if not page['history']:
                    c.rect(width-42,y+h/2-5,10,10)
            c.setFillColor(ink)
            c.setFont('Helvetica',9)
            c.drawString(24,78,foot(page))
            if page['notes']:
                c.setFillColor('#942D18')
                c.drawString(24,62,'  /  '.join(page['notes']))
            if not page['history']:
                c.setFillColor(ink)
                c.drawString(24,32,'Pelaksana  ___________________________             Pemeriksa  ___________________________             Packing  ___________________________')
            c.showPage()
    c.save()
    return buffer.getvalue()


def excel_file(pages, stamp):
    output=BytesIO()
    with xlsxwriter.Workbook(output,{'in_memory':True,'strings_to_formulas':False,'strings_to_urls':False}) as book:
        base = dict(font_name='Arial',font_size=10,valign='vcenter')
        title = book.add_format(dict(base,bold=True,font_size=14,font_color='#155E56'))
        head = book.add_format(dict(base,bold=True,bg_color='#155E56',font_color='white',align='center',border=1))
        cell = dict(base,border=1,align='center',text_wrap=True)
        plain = book.add_format(cell)
        product = book.add_format(dict(cell,align='left'))
        highlight = book.add_format(dict(cell,bg_color='#DBF1E9',bold=True))
        for n,page in enumerate(pages,1):
            sheet=book.add_worksheet(f'Dapur {n}')
            last=len(page['header'])-1
            sheet.set_landscape()
            sheet.set_paper(9)
            sheet.fit_to_pages(1,0)
            sheet.repeat_rows(0,3)
            sheet.freeze_panes(4,2)
            sheet.set_column(0,last,9)
            sheet.set_column(0,0,5)
            sheet.set_column(1,1,43)
            sheet.set_row(0,25)
            sheet.merge_range(0,0,0,last,heading(page),title)
            sheet.merge_range(1,0,1,last,page['title'])
            sheet.merge_range(2,0,2,last,f"{stamp}   /   Rev {page['version']}")
            sheet.write_row(3,0,page['header'],head)
            for i,row in enumerate(page['rows'],4):
                sheet.set_row(i,54)
                for j,value in enumerate(row):
                    sheet.write(i,j,value,product if j==1 else highlight if j==last-2 else plain)
            sheet.merge_range(i+2,0,i+2,last,foot(page))
            for j,note in enumerate(page['notes'],i+3):
                sheet.merge_range(j,0,j,last,note)
    return output.getvalue()
