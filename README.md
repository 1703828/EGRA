# EGRA — Simulació d'un eclipsi sobre terreny real

Projecte de l'assignatura Entorns Gràfics (EGRA). Autors: Alícia Martí, Oriol Mota i Elena Gutiérrez.

Aplicació en Python i OpenGL que representa en 3D l'**eclipsi total de Sol del 12 d'agost de 2026** sobre el relleu
real d'Espanya. També inclou els eclipsis del 2 d'agost de 2027 (total) i del 26 de gener de 2028 (anular).

La Terra, el Sol i la Lluna formen un model geomètric coherent: tots tres són en un mateix sistema de coordenades,
a la seva posició i mida reals. Sobre la Terra hi ha el relleu, els edificis i la fotografia aèria. L'ombra de la
Lluna es calcula per a cada punt de la superfície. Per això es pot observar l'eclipsi des d'un carrer, a 1,7 m sobre
el terra, i també allunyar-se fins a l'espai per veure com l'ombra creua la península.

---

## 1. Instal·lació i execució

### Entorn

El projecte fa servir Python 3.11 i OpenGL 3.3 core.

```bash
conda create -n egra -c conda-forge python=3.11 numpy scipy rasterio pyproj requests fiona geopandas
conda activate egra
pip install glfw moderngl PyGLM slimgui tifffile PyOpenGL trimesh Pillow laspy lazrs
```

La llista completa de llibreries és a `requirements.txt`.

### Executar

Des de l'arrel del repositori:

```bash
conda activate egra
python main.py
```

El programa s'obre a la plaça Cívica de la UAB, en pausa, una hora abans que comenci l'eclipsi.

**El primer cop:**

- El programa calcula uns fitxers auxiliars del terreny, i triga uns segons. Es poden preparar d'entrada amb
  `python scripts/preparar_dades.py`.
- Les zones de relleu de 5 m de les ubicacions catalanes no són al repositori (~140 MB). Es baixen un sol cop:

  ```bash
  python scripts/descarregar_mdt.py vic
  python scripts/descarregar_mdt.py escala
  python scripts/descarregar_mdt.py valles     # Cerdanyola, la UAB i Montmeló
  ```

  Sense aquestes zones el programa funciona igual. A les ubicacions on falten, prepara el relleu de 5 m del lloc
  automàticament (veure la secció 2).
- La Lluna en alta resolució (84 MB) es baixa amb `python scripts/descarregar_textures.py --alta`. Sense, es fa
  servir una textura d'1k.

El programa necessita connexió a Internet per baixar la fotografia aèria, els edificis i el relleu dels llocs nous.
Totes les dades es desen al disc i es reutilitzen. Sense connexió, funciona amb el que ja hi ha.

---

## 2. Què es pot fer

### Una sola càmera, del carrer a l'espai

La mateixa càmera va de l'espai fins als ulls d'una persona, a 1,7 m sobre el terra. La velocitat s'adapta a
l'altura: a prop del terra és la d'una persona caminant, i a milers de quilòmetres és de milers de km/s.

El temps és independent de la càmera. **P** només reprodueix o pausa, i la càmera es pot moure lliurement en
tots dos casos.

| Acció | Control |
|---|---|
| Moure la càmera | `W` `A` `S` `D` (en horitzontal), `E` / `Q` (pujar, baixar); `Ctrl` per anar més ràpid |
| Girar la mirada | Fletxes, o el ratolí capturat (`Tab` o clic dret per capturar-lo; `Tab` o `Esc` per alliberar-lo) |
| Arrossegar el terra | Botó esquerre, com a Google Earth; amb `Majúscules` orbita al voltant del centre de la pantalla |
| Apropar-se o allunyar-se | Roda del ratolí o dos dits al trackpad, cap al punt sota el cursor |
| Triar un punt d'observació | Doble clic al terreny: la càmera va als ulls (1,7 m) mirant el Sol |
| Veure l'ombra des de l'espai | `G`, i `G` un altre cop per tornar exactament on era |
| Reproduir / pausar | `P` o el botó de la barra de temps |

Mentre el temps avança, el punt d'observació queda fix i el panell ho avisa. La càmera no pot sortir d'un cub que
conté la Terra, la Lluna i el Sol durant tot l'eclipsi (`dades/navegacio.py`).

### Panells

- **Eclipsi** (a l'esquerra):
  - selector de l'eclipsi (2026, 2027 o 2028);
  - punt d'observació (Vic, Montmeló, Cerdanyola i la UAB), amb les coordenades, el nucli i el municipi del punt
    triat;
  - selector dels mapes de l'eclipsi.
- **Càmera** (a la dreta):
  - descàrregues en segon pla, amb una barra de progrés per feina;
  - botó *Mirar el Sol*;
  - *Què es dibuixa*: fotografia aèria, edificis, vegetació, ombres i noms de lloc, amb les atribucions;
  - les tecles.
- **Barra de temps** (a baix):
  - reproduir i pausar;
  - l'hora local, arrossegable;
  - marques a l'inici i al final de l'eclipsi i de la totalitat.

Qualsevol altre punt d'Espanya es pot triar amb un doble clic.

### Detall segons la vista

Quan la càmera s'acosta a un lloc d'Espanya, el programa hi prepara en segon pla el detall que falta, sense aturar
la navegació (`basecode/detall.py`):

1. **Relleu de 5 m** de l'IGN, en un quadrat de 6 × 6 km. Al voltant del punt que es mira, el relleu passa
   gradualment de 200 m a un vèrtex per cada píxel de 5 m, sense escletxes entre nivells.
2. **Edificis del Catastro**, amb l'altura mesurada pel LiDAR (ICGC a Catalunya, IGN a la resta d'Espanya). On no
   es pot mesurar, l'altura s'estima amb les plantes × 3 m, i aquests edificis es pinten de blau per distingir-los.
3. **Dades dels mapes de l'eclipsi**, si n'hi ha un d'actiu.

Tota la superfície té la **fotografia aèria** del PNOA (fins a ~0,22 m per píxel) i, fora d'Espanya, la de
Sentinel-2. Es baixa per teselles a mesura que cal (`basecode/mosaic.py`). Els edificis tenen façanes amb textures
de materials reals i cobertes amb la foto aèria del seu lloc. Si es vol, també es pot dibuixar la vegetació
mesurada pel LiDAR.

### Llum, ombres i atmosfera

- **Ombra de la Lluna**: per a cada punt es calcula quina part del Sol tapa la Lluna. Només s'enfosqueix la zona
  de l'ombra, i la resta de la cara de dia continua il·luminada.
- **Ombres del relleu i dels edificis** (*shadow mapping*, `basecode/ombres_relleu.py`). Són diferents de l'ombra
  de la Lluna: només treuen la llum directa del Sol.
- **Cel**: es calcula la dispersió de la llum a l'atmosfera (Rayleigh, Mie i ozó), tenint en compte l'ombra de la
  Lluna. A la totalitat, l'horitzó encara brilla. El mateix model dona el color de la llum del Sol, que és blanca
  amb el Sol alt i daurada a la posta, i el de la boira.
- **Sol i Lluna**: la Lluna fa servir les dades de la NASA (color de la LRO i relleu del LOLA). Des de l'espai, el
  Sol té una superfície animada.

### Mapes de l'eclipsi

Es trien al panell *Eclipsi*. Les llegendes tenen llindars fixos, que no canvien amb el zoom ni amb l'eclipsi.

| Mapa | Què mostra |
|---|---|
| **Ocultació (Lluna)** | Part del Sol tapada per la Lluna, al màxim o a l'hora actual. La totalitat es mostra a part |
| **Temps observable** | Part de l'eclipsi (de C1 a C4) en què es veu alguna part del Sol, tenint en compte el relleu, els edificis i, si es dibuixa, la vegetació. En 5 classes, també per a la fase central |
| **Ombres Toon Shading** | Les ombres del relleu i dels edificis en un sol color, calculades en directe a cada fotograma |

Les dades del temps observable es calculen per nivells de detall, segons la mida d'un píxel sobre el terra:

- tota la península a 200 m;
- blocs de 24 km a 25 m;
- cel·les de 3 km a 5 m;
- peces d'1 km amb els obstacles mesurats a 2 m.

*Mapa al punt d'observació* mostra el resultat per al punt triat i el desa en un fitxer CSV.

Els mapes no tenen en compte la meteorologia.

---

## 3. Model de l'eclipsi i precisió

- **Posicions del Sol i la Lluna**: efemèrides de JPL Horizons cada minut, passades a coordenades terrestres
  (ECEF) amb la precessió, la nutació i la rotació de la Terra (`dades/efemerides.py`).
- **Observador**: latitud, longitud i altitud sobre l'el·lipsoide WGS84 (`dades/geodesia.py`).
- **Part del Sol tapada**: des de cada punt, el Sol i la Lluna són dos discs, i la part tapada és l'àrea on se
  solapen (`dades/model_eclipsi.py`). Els contactes (C1–C4), el màxim i la posta surten d'aquesta geometria. **El
  model no s'ajusta a cap dada externa.**
- **Convencions**: el Sol té l'elevació aparent amb la refracció astronòmica de Bennett, i el relleu té la
  curvatura real de la Terra, sense exageració. Els càlculs es fan en temps universal (TU), i la interfície mostra
  l'hora local (CEST = TU + 2).

**Comparació amb fonts independents:**

| Comparació | Script | Resultat |
|---|---|---|
| Hores dels contactes contra el CNIG (9 punts) | `validar_model.py` | Diferència ≤ 1,2 s |
| Hores dels contactes contra el calculador de la NASA (2026: 9 punts; 2027 i 2028: 8) | `comparar_nasa.py --eclipsi <any>` | Diferència ≤ 3,9 s (2026), ≤ 5,5 s (2027) i ≤ 6,4 s (2028), que s'explica pel radi de la Lluna i pel ΔT |
| Eix de l'ombra contra la franja de totalitat del CNIG | `validar_ombra.py` | Sempre dins de la franja |

**Aproximacions conegudes:**

- La vora de la Lluna es considera llisa, sense muntanyes. Això pot fer variar els contactes ±1–3 s.
- No es corregeix el geoide (~50 m).
- La refracció real prop de l'horitzó no es coneix.

**Efectes il·lustratius, no validats:**

- l'adaptació de l'ull a la foscor;
- el halo i la corona;
- la superfície del Sol vista des de l'espai;
- els materials i les finestres de les façanes.

---

## 4. Organització del codi

```
main.py            Programa principal: coordina l'escena (temps, astres, cel, teclat i mapes)
ui.py              Interfície: panells Eclipsi i Càmera, barra de temps i noms de lloc (slimgui)
basecode/          Codi base de l'assignatura i els objectes gràfics propis
  engine.py, window.py, camera.py, objects.py, shaders.py, light.py, axis.py,
  meshloader.py, ui_panel.py     Fitxers originals del professor (sense modificar)
  terrain.py         Relleu (mode globus sobre la Terra i mode pla per als scripts)
  terra.py           La Terra: el·lipsoide amb textura, dia i nit i ombra de la Lluna
  astres.py, sol.py  El Sol, el halo, la Lluna i la llum de l'escena
  cel.py             El cel per dispersió atmosfèrica
  mosaic.py          Fotografia aèria per teselles
  detall.py          Detall segons la vista (relleu, edificis i alçàries en segon pla)
  edificis.py        Edificis del Catastro; textures_facanes.py: materials de les façanes
  vegetacio.py       Vegetació mesurada pel LiDAR (geometry shader)
  ombres_relleu.py   Ombres del relleu i dels edificis (shadow mapping)
  mapes.py           Mapes de l'eclipsi
  camera_exploracio.py, control_ratoli.py, camera_orbital.py, paret_cub.py   Càmera i navegació
  programes.py       Carrega shaders amb opcions (#define) i fitxers compartits (#include)
  shaders/           Shaders GLSL 3.30
dades/             Lectura de dades i càlculs, sense OpenGL
  efemerides.py, eclipsis.py, model_eclipsi.py   Posicions dels astres i model de l'eclipsi
  eclipse_data.py                                 Lectura de les dades oficials del CNIG
  geodesia.py, observador.py, navegacio.py       Coordenades, observador i límits de la càmera
  atmosfera.py                                    Dispersió de la llum i color del Sol
  data_io.py, mdt_wcs.py, blocs25.py, llocs.py    MDT: lectura, descàrrega i llocs nous
  catastro.py, edificis.py, alcaries.py, obstacles.py   Edificis, altures LiDAR i obstacles
  teselles.py, noms.py                            Fotografia aèria i noms de lloc
  visibilitat.py                                  Càlcul dels mapes (horitzó cap al Sol per a cada punt)
  feines.py                                       Feines en segon pla (fils i processos)
scripts/           Preparació de dades, descàrregues, proves i validacions
data/              Dades (veure la secció 5)
```

Com al repte 4 de l'assignatura, `main.py` defineix un `GraphicsEngine` que hereta de `GraphicsEngineBase`. Cada
objecte gràfic té el seu VBO, VAO i shader, i rep `m_proj`, `m_view` i `m_model`. El que no depèn d'OpenGL és a
`dades/`, i les dependències van en un sol sentit, dels gràfics cap a les dades.

**Coordenades i precisió.** L'escena treballa en quilòmetres i en coordenades terrestres (ECEF: X cap a la
longitud 0, Y cap a 90° E, Z cap al pol nord). La CPU fa els càlculs en doble precisió i la GPU rep cada objecte
relatiu a la càmera. La profunditat és logarítmica: un sol depth buffer serveix des d'1,7 m fins a la distància
del Sol. Les dades geogràfiques són en ETRS89 / UTM 30N (EPSG:25830).

**Feines en segon pla.** Les descàrregues i els càlculs llargs es fan en fils o en processos separats perquè el
dibuix no s'aturi. Només el fil principal crea els objectes OpenGL.

---

## 5. Dades (`data/`)

| Carpeta | Contingut | Al repositori |
|---|---|---|
| `mdt/` | Relleu de la península (200 m) i de Picos de Europa (5 m), de l'IGN | Sí |
| `mdt/zones/`, `mdt/llocs/`, `mdt/blocs25/` | Relleu de 5 m de les zones catalanes, relleu dels llocs nous i blocs de 25 m | No: es baixen sols o amb `descarregar_mdt.py` |
| `eclipsi2026/` | Dades oficials de l'eclipsi del CNIG (efemèrides, ombres i corbes) | Sí |
| `efemerides/` | Posicions del Sol i la Lluna (JPL Horizons) per als tres eclipsis | Sí |
| `nasa/` | Resultats del calculador de la NASA, per a la comparació | Sí |
| `textures/` | La Terra, la Lluna i les façanes | Sí; la Lluna en alta resolució, no |
| `edificis/`, `alcaries/`, `lidar/` | Catastro i alçàries LiDAR | No: es baixen sols |
| `cache/` | Fitxers que genera el programa (terreny, teselles i mapes) | No: es pot esborrar sense perill |

Com a molt es guarden 6 llocs nous al disc, i s'esborren primer els que fa més temps que no es fan servir.
`data/FONTS.md` explica la procedència, la resolució, el CRS, la llicència i com reproduir cada fitxer.

---

## 6. Scripts (`scripts/`)

Tots s'executen des de l'arrel del repositori, amb l'entorn `egra` activat.

**Preparació i descàrrega de dades:**

- `preparar_dades.py`: prepara els fitxers auxiliars del terreny.
- `descarregar_mdt.py`, `descarregar_efemerides.py`, `descarregar_textures.py`, `descarregar_textures_facanes.py`,
  `descarregar_edificis.py` i `descarregar_lidar.py`: baixen el relleu, les efemèrides, les textures, els edificis
  i el LiDAR.
- `preparar_visibilitat.py`: calcula d'entrada el mapa de tota la península per a un eclipsi.
- `preparar_noms_mapa.py`: prepara els noms de lloc que es mostren sobre el mapa.

**Validacions del model**, sense finestra:

- `validar_model.py`, `comparar_nasa.py`, `validar_ombra.py`: hores i ombra contra el CNIG i la NASA.
- `validar_visibilitat.py`, `validar_temps_visibilitat.py`: càlcul dels mapes contra un raig exacte.
- `validar_alcaries.py`: altures dels edificis estimades contra les mesurades.

**Proves del programa** (`prova_*.py`, i també `validar_horitzo.py`, `validar_ombres_relleu.py` i
`validar_edificis.py`): obren el programa amb la finestra amagada, simulen el teclat i el ratolí i comproven el
resultat.

- **Navegació i controls:** `prova_navegacio.py`, `prova_controls.py`.
- **Eclipsis i mapes:** `prova_eclipsis.py`, `prova_mapes.py`, `prova_consulta.py`.
- **Relleu i ombres:** `validar_horitzo.py`, `validar_ombres_relleu.py`.
- **Edificis:** `validar_edificis.py`, `prova_obstacles.py`.
- **Cel i vegetació:** `prova_cel.py`, `prova_vegetacio.py`.

Algunes proves preparen llocs nous i poden esborrar-ne d'antics del disc.

**Captures i estudis:**

- `captura*.py`: captures i temps per fotograma.
- `estudi_instancing.py`, `estudi_vegetacio*.py`: comparació entre *geometry shader* i *instancing*.
- `exercici_fotograma.py`: segueix un vèrtex del terreny fins al píxel de la pantalla.

---

## 7. Fonts i llicències

- **Relleu**: MDT de l'IGN (servei WCS i Centre de Descàrregues del CNIG). © Instituto Geográfico Nacional,
  CC BY 4.0.
- **Eclipsi 2026**: dades del CNIG (`https://visualizadores.ign.es/eclipses`). "Official astronomical information
  provided by the National Geographic Institute based on calculations made by the National Astronomical
  Observatory", CC BY 4.0.
- **Posicions del Sol i la Lluna**: JPL Horizons (NASA/JPL).
- **Comprovació externa**: "Eclipse Predictions by Fred Espenak, NASA's GSFC"; calculador de Xavier Jubier.
- **Edificis**: Catastro INSPIRE (Dirección General del Catastro).
- **Alçàries LiDAR**: ICGC i IGN, CC BY 4.0.
- **Fotografia aèria**:
  - PNOA cedit per © Instituto Geográfico Nacional, CC BY 4.0.
  - Sentinel-2 cloudless 2020 (https://s2maps.eu, EOX IT Services GmbH, dades modificades de Copernicus Sentinel),
    CC BY-NC-SA 4.0, ús no comercial.
- **Textures**:
  - NASA Visible Earth (Blue Marble) i NASA SVS (CGI Moon Kit), domini públic.
  - Façanes: ambientCG, CC0 1.0.
- **Noms de lloc i ubicacions**: Nomenclàtor Geogràfic Bàsic de l'IGN, CartoCiudad, geocodificador de l'ICGC i
  OpenStreetMap (© col·laboradors d'OpenStreetMap, ODbL).

El detall de cada fitxer és a `data/FONTS.md`.
