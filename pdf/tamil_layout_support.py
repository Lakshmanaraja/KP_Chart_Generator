from pathlib import Path
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
TRANSLATIONS = {'Primary profile': 'முதன்மைப் பண்பு', 'Secondary profile': 'இரண்டாம் நிலைப் பண்பு', 'Low possibility': 'குறைந்த வாய்ப்பு', 'Lowest possibility': 'மிகக் குறைந்த வாய்ப்பு', 'A character trait that may appear only if the recorded birth time is accurate up to 5 mins.': 'பதிவான பிறந்த நேரம் 5 நிமிடத் துல்லியத்தில் இருந்தால் வெளிப்படக்கூடிய பண்பு.', 'A character profile that may be exhibited temporarily.': 'தற்காலிகமாக வெளிப்படக்கூடிய பண்பு.', 'A character trait that may appear only if the recorded birth time is accurate to within 3 minutes.': 'பிறந்த நேரம் 3 நிமிடத் துல்லியத்தில் இருந்தால் வெளிப்படக்கூடிய பண்பு.', 'A character trait that may appear only if the recorded birth time is accurate to within 1 second. Results at this level are highly sensitive to birth-time accuracy and have a high chance of error.': 'பிறந்த நேரம் ஒரு வினாடித் துல்லியத்தில் இருந்தால் வெளிப்படக்கூடிய பண்பு. இந்த நிலையில் முடிவுகள் பிறந்த நேரத்தை மிகவும் சார்ந்துள்ளதால் பிழை வாய்ப்பு அதிகம்.', 'A Note to Parents': 'பெற்றோருக்கு ஒரு குறிப்பு', 'This report is built to support understanding, not dictate who your child should be.': 'இந்த அறிக்கை உங்கள் குழந்தையைப் புரிந்துகொள்ள உதவுகிறது.', 'Our goal is not to enforce pressure, but to help you better understand your child and reduce distress from social trends, outside expectations, or differences.': 'சமூகப் போக்குகள், வெளிப்புற எதிர்பார்ப்புகள் மற்றும் வேறுபாடுகளால் ஏற்படும் மன அழுத்தத்தைக் குறைத்து, குழந்தையை நன்கு புரிந்துகொள்ள உதவுவதே எங்கள் நோக்கம்.', 'Reading Guide': 'வாசிப்பு வழிகாட்டி', 'Understanding Your Child': 'உங்கள் குழந்தையைப் புரிந்துகொள்ளுங்கள்', 'Understanding Your Child: A Guide for Parents': 'உங்கள் குழந்தையைப் புரிந்துகொள்ளுங்கள் – பெற்றோருக்கான வழிகாட்டி', 'A Comprehensive Guide for Parents': 'பெற்றோருக்கான முழுமையான வழிகாட்டி', 'CHILD PERSONALITY & BEHAVIOURAL BLUEPRINT': 'குழந்தையின் ஆளுமையும் நடத்தையும்', 'Comprehensive Personality & Behavioural Blueprint': 'ஆளுமை மற்றும் நடத்தை பற்றிய முழுமையான விளக்கம்', 'Date of Birth': 'பிறந்த தேதி', 'Time of Birth': 'பிறந்த நேரம்', 'Place of Birth': 'பிறந்த இடம்', 'Timezone': 'நேர மண்டலம்', 'Report Prepared by': 'அறிக்கையைத் தயாரித்தவர்', 'Thiru Lakshman': 'திரு லட்சுமண்', 'Time Science Researcher & Astrologer': 'டைம் சயின்ஸ் ஆராய்ச்சியாளர் மற்றும் ஜோதிடர்', 'Chat on WhatsApp': 'வாட்ஸ்அப்பில் பேசவும்', 'Visit Website': 'இணையதளத்தைப் பார்வையிடவும்', 'Read this before proceeding': 'தொடர்வதற்கு முன் இதைப் படிக்கவும்', 'This report is based on 12 years of research. Please read each line carefully, as every detail may be important.': 'இந்த அறிக்கை 12 ஆண்டுகால ஆராய்ச்சியின் அடிப்படையில் தயாரிக்கப்பட்டது. ஒவ்வொரு விவரமும் முக்கியமாக இருக்கலாம் என்பதால் கவனமாகப் படிக்கவும்.', 'How to Read Conflicting Traits': 'மாறுபட்ட பண்புகளைப் புரிந்துகொள்வது', 'Primary traits': 'முதன்மைப் பண்புகள்', 'Other category traits': 'பிற வகைப் பண்புகள்', 'Primary + other category traits': 'முதன்மை மற்றும் பிற பண்புகள்', 'Both traits appear as Primary': 'இரண்டும் முதன்மைப் பண்புகள்', 'Uncommon': 'அரிது', 'Your child will show the ': 'உங்கள் குழந்தை அதிகமாகக் காட்டுவது ', 'Primary trait most often': 'முதன்மைப் பண்பு', 'Other traits appear in specific situations and may ': 'பிற பண்புகள் குறிப்பிட்ட சூழலில் வெளிப்பட்டு ', 'change over time': 'காலத்துடன் மாறலாம்', 'Both ': 'இரு ', 'behaviors are strong': 'பண்புகளும் வலுவாக உள்ளன', '(.unused)': '', 'difficult to predict': 'கணிப்பது கடினம்', ' which appears in a given situation.': ' எந்தச் சூழலில் எது வெளிப்படும் என்பதை.', ' (unused)': '', 'How You Can Help': 'நீங்கள் எப்படி உதவலாம்', 'Page': 'பக்கம்', 'Subjects': 'பாடங்கள்', 'Entertainment': 'பொழுதுபோக்கு', 'Education and Learning': 'கல்வியும் கற்றலும்', 'Mobile Phone': 'கைப்பேசி', 'Personality': 'ஆளுமை', 'Belief': 'நம்பிக்கை', 'Passion': 'ஆர்வம்', 'House Hold Activities': 'வீட்டு வேலைகள்', 'Business': 'வணிகம்', 'Manufacturing': 'உற்பத்தி', 'Health': 'உடல்நலம்', 'Pet Animals': 'செல்லப்பிராணிகள்', 'Sleep': 'உறக்கம்', 'Aspirant': 'விருப்பங்கள்', 'Writing': 'எழுதுதல்', 'Social Media': 'சமூக ஊடகம்', 'Daily Life': 'அன்றாட வாழ்க்கை', 'Isolation': 'தனிமை', 'Smell Sensitivity': 'வாசனை உணர்திறன்', 'Education Qualification': 'கல்வித் தகுதி', 'Profession': 'தொழில்', 'Food Preferences': 'உணவு விருப்பங்கள்', 'People Interactions': 'மனிதர்களுடன் பழகுதல்', 'Tools': 'கருவிகள்', 'Speaking': 'பேச்சு', 'Designer': 'வடிவமைப்பாளர்', 'Drive': 'வாகனம் ஓட்டுதல்', 'Dreams': 'கனவுகள்', 'Arrangements': 'ஏற்பாடுகள்', 'Skills': 'திறன்கள்', 'Spending': 'செலவு', 'Places': 'இடங்கள்', 'Marriage and Partner': 'திருமணமும் வாழ்க்கைத்துணையும்', 'Job': 'வேலை', 'Design': 'வடிவமைப்பு', 'Health Issues': 'உடல்நலப் பிரச்சினைகள்', 'Research': 'ஆராய்ச்சி', 'Things': 'பொருட்கள்', 'Dress Color': 'ஆடை நிறம்', 'Travel': 'பயணம்', 'Industry or Domain': 'தொழில்துறை அல்லது துறை', 'Life': 'வாழ்க்கை', 'Others': 'பிற', 'Social Circle': 'நட்பு வட்டம்', 'Wellness': 'நலவாழ்வு', 'Languages': 'மொழிகள்', 'Places and Things': 'இடங்களும் பொருட்களும்'}
def register():
    for name, file in [("Tamil","NotoSansTamil-Regular.ttf"),("TamilBold","NotoSansTamil-Bold.ttf")]:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(Path(__file__).parent / "fonts" / file), shapable=True))

from io import BytesIO
from PIL import Image, ImageDraw, ImageFont, features
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Flowable
from html import unescape
import re
from functools import lru_cache

SCALE = 2
@lru_cache(maxsize=24)
def font(bold, size):
    if not features.check("raqm"):
        raise RuntimeError("Tamil rendering requires Pillow with libraqm")
    path = Path(__file__).parent / "fonts" / ("NotoSansTamil-Bold.ttf" if bold else "NotoSansTamil-Regular.ttf")
    return ImageFont.truetype(str(path), round(size * SCALE), layout_engine=ImageFont.Layout.RAQM)

@lru_cache(maxsize=4096)
def measure(text, size, bold=False):
    return font(bold, size).getlength(str(text)) / SCALE

def lines_for(text, size, width, bold=False):
    result = []
    for paragraph in str(text).split("\n"):
        line = ""
        for word in paragraph.split():
            candidate = (line + " " + word).strip()
            if line and measure(candidate, size, bold) > width:
                result.append(line)
                line = word
            else:
                line = candidate
        result.append(line)
    return result or [""]

def paint(c, text, x, baseline, size, bold, color, align="left"):
    text = str(text)
    ft = font(bold, size)
    box = ft.getbbox(text, anchor="ls")
    if box[2] <= box[0] or box[3] <= box[1]:
        return
    width = measure(text, size, bold) if align != "left" else 0
    if align == "center": x -= width / 2
    if align == "right": x -= width
    im = Image.new("RGBA", (box[2]-box[0]+4, box[3]-box[1]+4))
    rgb = color.rgb() if hasattr(color, "rgb") else (0,0,0)
    fill = tuple(round(v*255) for v in rgb) + (255,)
    ImageDraw.Draw(im).text((2-box[0], 2-box[1]), text, font=ft, fill=fill, anchor="ls")
    try:
        c.drawImage(ImageReader(im), x + (box[0]-2)/SCALE,
                    baseline - (box[3]+2)/SCALE, im.width/SCALE, im.height/SCALE, mask="auto")
    finally:
        im.close()

class TamilCanvas(Canvas):
    def _text(self, x, y, text, align, method, kwargs):
        if any("\u0b80" <= ch <= "\u0bff" for ch in str(text)):
            paint(self, text, x, y, self._fontsize, "Bold" in self._fontname,
                  self._fillColorObj, align)
        else:
            kwargs["shaping"] = True
            method(x, y, text, **kwargs)
    def drawString(self, x, y, text, **kwargs):
        self._text(x,y,text,"left",super().drawString,kwargs)
    def drawCentredString(self, x, y, text, **kwargs):
        self._text(x,y,text,"center",super().drawCentredString,kwargs)
    def drawRightString(self, x, y, text, **kwargs):
        self._text(x,y,text,"right",super().drawRightString,kwargs)

class TamilParagraph(Flowable):
    def __init__(self, text, style):
        super().__init__()
        self.text = unescape(str(text).replace("<br/>", "\n"))
        self.style = style
    def wrap(self, width, height):
        self.lines = lines_for(self.text, self.style.fontSize, width)
        self.width, self.height = width, len(self.lines)*self.style.leading
        return self.width, self.height
    def draw(self):
        for i, line in enumerate(self.lines):
            paint(self.canv, line, 0, self.height - self.style.fontSize - i*self.style.leading,
                  self.style.fontSize, False, self.style.textColor)
