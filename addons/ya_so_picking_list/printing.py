from io import BytesIO
from xml.sax.saxutils import escape

import xlsxwriter
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, PageBreak, Spacer

INK = '#18333E'
TEAL = '#11645C'
MINT = '#D9EFE9'
PALE = '#F1F6F7'
ALERT = 'BoM paket berubah. Gunakan isi saat konfirmasi SO di lembar ini dan periksa sebelum merakit.'


def render_pdf(pages, label, stamp):
    out = BytesIO()
    doc = SimpleDocTemplate(out,pagesize=A4,leftMargin=27,rightMargin=27,topMargin=53,bottomMargin=50,
                            title='Picking List Sales Order')
    width = doc.width-12
    def frame(c,doc):
        c.setFillColor(HexColor(TEAL))
        c.setFont('Helvetica-Bold',10)
        c.drawString(33,807,label)
        c.setFont('Helvetica',8)
        c.drawRightString(562,807,stamp)
        c.setStrokeColor(HexColor(TEAL))
        c.line(33,797,562,797)
        c.drawString(33,28,'PACKING    /    SALES ORDER')
        c.drawRightString(562,28,f'Halaman {doc.page}')
    def para(text,size=9,bold=False,color=INK,align=0):
        style=ParagraphStyle('item',fontName='Helvetica-Bold' if bold else 'Helvetica',
                             fontSize=size,leading=size+3,textColor=HexColor(color),alignment=align)
        return Paragraph(escape(str(text)).replace('\n','<br/>'),style)
    flow=[]
    for page in pages:
        if flow:
            flow.append(PageBreak())
        flow.extend([para(page['title'],17,True),Spacer(1,6),para(page['subtitle'],12,True,TEAL),
                     Spacer(1,5),para(page['info']),Spacer(1,10)])
        if page['warning']:
            flow.extend([para(ALERT,9,True,'#A1441C'),Spacer(1,8)])
        grid=[[para(h,8,True,'#FFFFFF',1) for h in page['headers']]]
        styles=[('BACKGROUND',(0,0),(-1,0),HexColor(INK)),('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                ('GRID',(0,0),(-1,-1),0.45,HexColor('#93A8AC')),
                ('LEFTPADDING',(0,0),(-1,-1),3),('RIGHTPADDING',(0,0),(-1,-1),3),
                ('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]
        for i,(kind,values) in enumerate(page['rows'],1):
            if kind=='group':
                grid.append([para(values[0],9,True,TEAL)]+['']*7)
                styles.extend([('SPAN',(0,i),(-1,i)),('BACKGROUND',(0,i),(-1,i),HexColor(MINT)),
                               ('NOSPLIT',(0,i),(-1,i+1))])
                continue
            if kind=='kit':
                styles.extend([('BACKGROUND',(0,i),(-1,i),HexColor(MINT)),('NOSPLIT',(0,i),(-1,i+1))])
            elif kind=='part':
                styles.append(('LEFTPADDING',(1,i),(1,i),13))
            if kind!='kit':
                styles.append(('BACKGROUND',(4,i),(4,i),HexColor(PALE)))
            grid.append([para(('[    ]' if j==7 else str(v).replace('.',',') if isinstance(v,float) else v),
                              9,kind=='kit' or j==4,INK,0 if j==1 else 1) for j,v in enumerate(values)])
        table=Table(grid,colWidths=[width*n/100 for n in page['widths']],repeatRows=1)
        table.setStyle(TableStyle(styles))
        flow.extend([table,Spacer(1,25),para('Disiapkan  ___________________         Diperiksa  ___________________         Diserahkan  ___________________',8)])
    doc.build(flow,onFirstPage=frame,onLaterPages=frame)
    return out.getvalue()


def render_excel(pages,label,stamp):
    out=BytesIO()
    with xlsxwriter.Workbook(out,{'in_memory':True,'strings_to_formulas':False,'strings_to_urls':False}) as book:
        def fmt(**kw):
            return book.add_format(dict(font_name='Arial',font_size=10,valign='vcenter',text_wrap=True,**kw))
        heading=fmt(bold=True,font_color=TEAL)
        head=fmt(bold=True,bg_color=INK,font_color='white',align='center',border=1)
        warn=fmt(bold=True,font_color='#A1441C')
        plain=fmt()
        cells={(style,j):fmt(border=1,align='left' if j==1 else 'center',
                bg_color=MINT if style=='kit' else PALE if j==4 else 'white',
                bold=style=='kit' or j==4,indent=int(style=='part' and j==1))
               for style in ('kit','line','part','recipient') for j in range(8)}
        for n,p in enumerate(pages,1):
            ws=book.add_worksheet(f"{n:02d} "+p['title'].split(' ')[0])
            ws.set_paper(9)
            ws.fit_to_pages(1,0)
            ws.set_footer('&LPacking   /   Sales Order&R&P / &N')
            for j,w in enumerate(p['widths']):
                ws.set_column(j,j,w*1.23)
            texts=[p['title'],label+'    /    '+stamp,p['subtitle'],p['info']]
            if p['warning']:
                texts.append(ALERT)
            for i,t in enumerate(texts):
                ws.merge_range(i,0,i,7,t,heading if i in (0,2) else warn if i==4 else plain)
                ws.set_row(i,20*sum(1+len(s)//95 for s in t.splitlines()))
            first=len(texts)
            ws.write_row(first,0,p['headers'],head)
            ws.set_row(first,28)
            ws.freeze_panes(first+1,2)
            ws.repeat_rows(0,first)
            for i,(style,values) in enumerate(p['rows'],first+1):
                if style=='group':
                    ws.merge_range(i,0,i,7,values[0],heading)
                    ws.set_row(i,23)
                else:
                    ws.set_row(i,max(30,16*(1+len(values[1])//30)))
                    for j,v in enumerate(values):
                        ws.write(i,j,v,cells[style,j])
            ws.merge_range(i+2,0,i+2,7,'Disiapkan __________________    Diperiksa __________________    Diserahkan __________________',plain)
    return out.getvalue()
