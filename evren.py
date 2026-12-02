"""
Geniş tarama evreni — saf Python. Günde bir kez taranan semboller.
  - Binance: hacmi yeterli tüm USDT coinleri (her taramada canlı liste, stabil coinler hariç)
  - BIST, ABD, Almanya (DAX 40) büyük hisseleri, forex çiftleri: aşağıdaki listeler (Yahoo sembolleri)
Listeler elle tutulur; endeks bileşenleri değişirse güncelleyin. Veri gelmeyen sembol atlanır.

Test (2026-11, günlük, maliyet dahil, bugünün büyükleri seçildiği için iyimser):
  altcoin 10/15 kârlı (düşüşler %55–100), BIST 14/14 kârlı ama 0/14 al-tutu geçti,
  ABD 12/14 kârlı ama 0/14 al-tutu geçti. Hisselerde kural risk göstergesidir.
"""
from __future__ import annotations

import json
import ssl
import urllib.request

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()

BIST = ("THYAO GARAN AKBNK ASELS BIMAS EREGL KCHOL SAHOL SISE TUPRS YKBNK ISCTR FROTO TOASO TCELL TTKOM "
        "PGSUS TRALT PETKM SASA HEKTS EKGYO ARCLK ENKAI VAKBN HALKB TAVHL MGROS ULKER DOHOL AEFES OTKAR "
        "KRDMD GUBRF ALARK TKFEN VESTL CCOLA AKSEN ODAS ENJSA SOKM KONTR ASTOR OYAKC CIMSA MAVI TSKB "
        "SKBNK BRSAN").split()
ABD = ("AAPL MSFT NVDA AMZN GOOGL META TSLA AVGO BRK-B JPM V MA UNH XOM JNJ WMT PG HD COST ORCL "
       "NFLX AMD CRM KO PEP BAC ABBV MRK CVX ADBE TMO LLY MCD CSCO ACN INTC QCOM IBM DIS NKE "
       "BA CAT GS MS PFE T VZ UBER PYPL PLTR COIN MSTR").split()
ALMANYA = ("SAP.DE SIE.DE ALV.DE DTE.DE MUV2.DE AIR.DE MBG.DE BMW.DE BAS.DE BAYN.DE IFX.DE DBK.DE "
           "ADS.DE VOW3.DE DHL.DE RWE.DE EOAN.DE HEN3.DE DB1.DE MRK.DE BEI.DE CBK.DE CON.DE DTG.DE "
           "FRE.DE HNR1.DE MTX.DE PAH3.DE QIA.DE RHM.DE SHL.DE SY1.DE VNA.DE ZAL.DE ENR.DE HEI.DE "
           "P911.DE SRT3.DE BNR.DE").split()
FOREX = ("EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF NZDUSD EURGBP EURJPY GBPJPY EURCHF AUDJPY "
         "USDTRY EURTRY GBPTRY").split()

# Binance'te coin sayılmayanlar
STABIL = {"USDC", "FDUSD", "TUSD", "DAI", "USDP", "BUSD", "EUR", "AEUR", "USDE", "PYUSD", "USD1", "XUSD",
          "EURI", "BFUSD", "USDS", "RLUSD", "GBP", "TRY", "BRL", "PAXG", "WBTC", "WBETH", "BNSOL", "U"}
HARIC_ETIKET = {"stablecoin", "bStocks", "tCommodities"}  # Binance etiketleri: stabil, hisse tokenı, emtia tokenı
MIN_HACIM = 1_000_000  # 24 saatlik en az 1 milyon USDT işlem hacmi (ölü coinler atlanır)


def _json(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.load(r)


def binance_coinler(min_hacim: float = MIN_HACIM) -> list[tuple[str, bool]]:
    """Hacme göre sıralı Binance USDT coinleri: [(coin, izlemede_mi), ...].
    izlemede_mi: Binance'in 'Monitoring' (yüksek risk, listeden çıkarılabilir) etiketi."""
    try:
        urunler = _json("https://www.binance.com/bapi/asset/v2/public/asset-service/product/get-products?includeEtf=true")["data"]
        out = []
        for x in urunler:
            etiket = set(x.get("tags") or [])
            if (x.get("q") != "USDT" or x.get("st") != "TRADING" or x.get("b") in STABIL or etiket & HARIC_ETIKET
                    or float(x.get("qv") or 0) < min_hacim):
                continue
            out.append((float(x["qv"]), x["b"], "Monitoring" in etiket))
        return [(b, m) for _, b, m in sorted(out, reverse=True)]
    except Exception:
        pass
    for host in ("https://api.binance.com", "https://data-api.binance.vision"):  # yedek: etiketsiz liste
        try:
            veri = _json(f"{host}/api/v3/ticker/24hr")
            out = [(float(t["quoteVolume"]), t["symbol"][:-4]) for t in veri if t["symbol"].endswith("USDT")
                   and t["symbol"][:-4] not in STABIL and not t["symbol"][:-4].endswith(("UP", "DOWN", "BULL", "BEAR"))
                   and float(t.get("quoteVolume", 0)) >= min_hacim]
            return [(b, False) for _, b in sorted(out, reverse=True)]
        except Exception:
            continue
    raise RuntimeError("Binance coin listesi alınamadı")


FX_KODLAR = {"USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD", "TRY", "SEK", "NOK", "DKK", "PLN",
             "HUF", "CZK", "MXN", "ZAR", "CNY", "CNH", "HKD", "SGD", "INR", "BRL", "RUB", "KRW"}


# Borsa İstanbul'da işlem gören tüm hisseler (İş Yatırım listesi, 2026-12; 629 kod, hepsi Yahoo'da .IS ile doğrulandı,
# 598'inde 205+ günlük veri var; yeniler veri biriktikçe analize girer). Güncellemek: README "BIST listesi".
BIST_TUM = (
    "A1CAP A1YEN AAGYO ACSEL ADEL ADESE ADGYO AEFES AFYON AGESA AGHOL AGROT AGYO AHGAZ AHSGY AKBNK AKCNS "
    "AKENR AKFGY AKFIS AKFYE AKGRT AKHAN AKMGY AKSA AKSEN AKSGY AKSUE AKYHO ALARK ALBRK ALBTN ALCAR ALCTL "
    "ALFAS ALGYO ALKA ALKIM ALKLC ALTNY ALVES ANELE ANGEN ANHYT ANSGR ARASE ARCLK ARDYZ ARENA ARFYE ARMGD "
    "ARSAN ARTMS ARZUM ASELS ASGYO ASTOR ASUZU ATAGY ATAKP ATATP ATATR ATEKS ATLAS ATSYH AVGYO AVHOL AVOD "
    "AVPGY AVTUR AYCES AYDEM AYEN AYES AYGAZ AZTEK BAGFS BAHKM BAKAB BALAT BALSU BANVT BARMA BASCM BASGZ "
    "BAYRK BEGYO BERA BESLR BESTE BETAE BEYAZ BFREN BIENY BIGCH BIGEN BIGTK BIMAS BINBN BINHO BIOEN BIZIM "
    "BJKAS BKRGY BLCYT BLUME BMSCH BMSTL BNTAS BOBET BORLS BORSK BOSSA BRISA BRKO BRKSN BRKVY BRLSM BRMEN "
    "BRSAN BRYAT BSOKE BTCIM BUCIM BULGS BURCE BURVA BVSAN BYDNR CANTE CASA CATES CCOLA CELHA CEMAS CEMTS "
    "CEMZY CEOEM CGCAM CIMSA CITAS CLEBI CMBTN CMENT CONSE COSMO CRDFA CRFSA CUSAN CVKMD CWENE DAGI DAPGM "
    "DARDL DCTTR DENGE DERHL DERIM DESA DESPC DEVA DGATE DGGYO DGNMO DIRIT DITAS DMRGD DMSAS DNISI DOAS "
    "DOCO DOFER DOFRB DOGUB DOHOL DOKTA DSTKF DUNYH DURDO DURKN DYOBY DZGYO EBEBK ECILC ECOGR ECZYT EDATA "
    "EDIP EFOR EGEEN EGEGY EGEPO EGGUB EGPRO EGSER EKDMR EKGYO EKIM EKIZ EKOS EKSUN ELITE EMKEL EMNIS "
    "EMPAE ENDAE ENERY ENJSA ENKAI ENPRA ENSRI ENTRA EPLAS ERBOS ERCB EREGL ERSU ESCAR ESCOM ESEN ETILR "
    "ETYAT EUHOL EUKYO EUPWR EUREN EUYO EYGYO FADE FENER FLAP FMIZP FONET FORMT FORTE FRIGO FRMPL FROTO "
    "FZLGY GARAN GARFA GATEG GEDIK GEDZA GENIL GENKM GENTS GEREL GESAN GIPTA GLBMD GLCVY GLRMK GLRYH "
    "GLYHO GMTAS GOKNR GOLDA GOLTS GOODY GOZDE GRNYO GRSEL GRTHO GSDDE GSDHO GSRAY GUBRF GUNDG GWIND "
    "GZNMI HALKB HATEK HATSN HDFGS HEDEF HEKTS HKTM HLGYO HOROZ HRKET HTTBT HUBVC HUNER HURGZ ICBCT ICUGS "
    "IDGYO IEYHO IHAAS IHEVA IHGZT IHLAS IHLGM IHYAY IMASM INDES INFO INGRM INTEK INTEM INTET INVEO INVES "
    "ISATR ISBIR ISBTR ISCTR ISDMR ISFIN ISGSY ISGYO ISKPL ISKUR ISMEN ISSEN ISVEA ISYAT IZENR IZFAS "
    "IZINV IZMDC JANTS KAPLM KARCL KAREL KARSN KARTN KATMR KAYSE KBORU KCAER KCHOL KENT KERVN KFEIN KGYO "
    "KIMMR KLGYO KLKIM KLMSN KLNMA KLRHO KLSER KLSYN KLYPV KMPUR KNFRT KOCMT KONKA KONTR KONYA KOPOL "
    "KORDS KOTON KPEKS KRDMA KRDMB KRDMD KRGYO KRONT KRPLS KRSTL KRTEK KRVGD KSTUR KTLEV KTSKR KUTPO "
    "KUVVA KUYAS KZBGY KZGYO LIDER LIDFA LILAK LINK LKMNH LMKDC LOGO LRSHO LUKSK LXGYO LYDHO LYDYE MAALT "
    "MACKO MAGEN MAKIM MAKTK MANAS MARBL MARMR MARTI MASFN MAVI MCARD MEDTR MEGAP MEGMT MEKAG MEPET MERCN "
    "MERIT MERKO METEN METRO MEYSU MGROS MHRGY MIATK MMCAS MNDRS MNDTR MOBTL MOGAN MOPAS MPARK MRGYO "
    "MRSHL MSGYO MTRKS MTRYO MZHLD NATEN NETAS NETCD NETGL NIBAS NTGAZ NTHOL NUGYO NUHCM OBAMS OBASE ODAS "
    "ODINE OFSYM ONCSM ONRYT ORCAY ORGE ORMA ORZAX OSMEN OSTIM OTKAR OTTO OYAKC OYAYO OYLUM OYYAT OZATD "
    "OZGYO OZKGY OZRDN OZSUB OZYSR PAGYO PAHOL PAMEL PAPIL PARSN PASEU PATEK PCILT PEKGY PENGD PENTA "
    "PETKM PETUN PGSUS PINSU PKART PKENT PLTUR PNLSN PNSUT POLHO POLTK PRDGS PRKAB PRKME PRZMA PSDTC "
    "PSGYO QNBFK QNBTR QUAGR QUICK RALYH RAYSG REEDR RGYAS RNPOL RODRG RTALB RUBNS RUZYE RYGYO RYSAS "
    "SAFKR SAHOL SAMAT SANEL SANFM SANKO SARAE SARKY SASA SAYAS SDTTR SEGMN SEGYO SEKFK SEKUR SELEC SELVA "
    "SERNT SEYKM SILVR SISE SKBNK SKTAS SKYLP SKYMD SMART SMRTG SMRVA SNGYO SNICA SNPAM SODSN SOHOE SOKE "
    "SOKM SONME SRVGY SSAAT SUMAS SUNTK SURGY SUWEN SVGYO TABGD TARKM TATEN TATGD TAVHL TBORG TCELL TCKRC "
    "TDGYO TEHOL TEKTU TEZOL TGSAS THYAO TKFEN TKNKA TKNSA TLMAN TMPOL TMSN TNZTP TOASO TRALT TRCAS TRENJ "
    "TRGYO TRHOL TRILC TRMET TSGYO TSKB TSPOR TTKOM TTRAK TUCLK TUKAS TUPRS TUREX TURGG TURSG UCAYM UFUK "
    "ULAS ULKER ULUFA ULUSE ULUUN UNLU USAK USHOL VAKBN VAKFA VAKFN VAKKO VANGD VBTYZ VERTU VERUS VESBE "
    "VESTL VEYAS VKFYO VKGYO VKING VRGYO VSNMD YAPRK YATAS YAYLA YBTAS YEOTK YESIL YGGYO YIGIT YKBNK "
    "YKSLN YONGA YUNSA YYAPI YYLGD ZEDUR ZERGY ZGYO ZOREN ZRGYO "
).split()


GRUPLAR = {"bist": ("🇹🇷 BIST (tüm hisseler)", BIST_TUM), "abd": ("🇺🇸 ABD hisseleri", ABD),
           "almanya": ("🇩🇪 Almanya (DAX)", ALMANYA), "forex": ("💱 Forex", FOREX)}
