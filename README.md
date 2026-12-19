# Knihobot Matcher

Vyhľadáva knižné inzeráty na Bazoši, napáruje ich na matky v katalógu bookbot a vyberie tie, ktoré by bolo výhodné kúpiť do Excelu. Automaticky ráta s minimálnou výkupnou cenou pri 80% - 1.19 eur.

# Spôsob fungovania v skratke

1. Program prechádza inzeráty v rubrike knihy. V `main.py` je možné nastaviť ďalšie filtrovanie, napr. iba okolie Bratislavy.
2. Ignorujú sa inzeráty, ktoré spĺňajú aspoň jednu z podmienok:
   - boli už spracované
   - nemajú fotky
   - nepredávajú knihy (napr. predávajú časopisy, mapy, skriptá, materiály na prijímačky, ...)
   - predávajú kuchárky

3. Claude určí približný počet kníh
4. Claude sparsuje inzerát.
   - napáruje knihy na číslo matky (pre Claude je to `catalog_id`), pričom použije všetko, čo je v inzeráte. Popis, priložené fotky, prípadne ISBN, ak je vidno. V podstate hľadá ako bežný človek na stránke. Hľadá vo vyhľadávači, môže si pozrieť detail knihy, jazykové verzie, vydania; vydanie overuje fotkou.
   - určí, či kniha je predaná alebo nie (samozrejme, predanú nepáruje)
   - priradí cenu z inzerátu
   - knihy predávané spolu dá do spolu do rovnakej grupy

5. Vyhodnotí sa, či je inzerát výhodný.
   - ak Claude odhadol počet kníh nad `MIN_ESTIMATED_COUNT_TO_TAKE`, inzerát je označený ako výhodný, pretože väčšinou sú takéto inzeráty za odvoz a oplatí sa na ne pozrieť
   - profiť je nad `MIN_PROFIT`; do profitu sa počítajú iba:
     - ešte nepredané knihy
     - knihy, ktoré sú vo watchdogu alebo sú na sklade najviac 2 ks
     - hodnotné knihy s minimálnou výkupnou cenou nad `MIN_GROUP_PROFIT`

6. Program priebežne ukladá progress do súboru, takže je možné ho kedykoľvek zastaviť alebo dôjdu AI tokeny :P

7. Po skončení sa výhodné inzeráty exportujú do excelového súboru.

# First run

```bash
# in the repo dir, create a new virtual environment and activate
python3 -m venv venv
source venv/bin/activate

# install the dependencies
pip install -r requirements.txt
```

Treba si skontrolovať, či je `main.py` nastavený správne. Chceme vyhľadávať na celom Slovensku alebo iba v okolí Bratislavy? Máme nejaké konkrétne adresy inzerátov na párovanie? Momentálne funguje iba na slovenskom bazoši a bookbote.

```bash
python3 main.py
```

Nie je problém kedykoľvek program zastaviť.

# Example

Napríklad takto môže vyzerať priebeh programu. Ukážka je na jednom konkrétnom inzeráte, pri bežnom používaní sa inzeráty spracovávajú asynchrónne.

![An example run](./examples/matcher_in_action.gif)

Takto vyzerá výsledný Excel report na tento konkrétny inzerát:
![An example excel report](./examples/excel_report.png)

# Sales Export

Keď je knižiek vo výkupe veľa, celkom sa hodí urobiť prehľadnú tabuľku. 

Po spustení `adonis_sales_export.js` v konzole na slovenskom bookbot účte sa predané knižky exportujú do CSV, ktorý sa dá potom importovať do Google Sheets.

![An example Google Sheets dashboard](./examples/dashboard.png)