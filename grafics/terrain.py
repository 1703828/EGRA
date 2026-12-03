"""
Terreny: MDT dibuixat sobre la Terra (T2-T6).

- Cada vertex es posa a la seva latitud i longitud reals sobre l'el·lipsoide WGS84, en coordenades terrestres (ECEF),
  i la llum i l'ombra de la Lluna es calculen per a cada punt. Les posicions es guarden relatives a l'origen del
  terreny (float32 n'hi ha prou) i es dibuixen relatives a la camera.
- L'altura de cada vertex la calcula la CPU (atribut in_h): aixi la CPU sap exactament quins triangles es dibuixen, i
  els ulls de l'observador es poden posar a 1,7 m de la superficie dibuixada (alcada_dibuixada_uv).
- Les normals es fan al fragment shader amb el pendent a la resolucio del fitxer (5 m), i alla tambe hi ha el mar,
  les faldilles, la boira, la fotografia aeria i els mapes de l'eclipsi (grafics/shaders/terrain.frag).
- Segueix l'estructura dels objectes del repte 4 (get_vbo, get_vao, get_shader_program, on_init,
  render, destroy); la camera escriu m_proj i m_view.
- Nivells de detall: la graella general del fitxer (com a maxim data_io.vertexs_maxims per costat)
  i un pegat dens al voltant de l'observador, amb un vertex per pixel del fitxer (MIDA_PEGAT pixels
  per costat). La graella general no es dibuixa dins del pegat ni dins dels terrenys mes detallats
  que hi ha a sobre (forats). A la vora de cada nivell, l'altura passa suaument a la del nivell de
  sota (transicio), perque no hi hagi esglaons ni escletxes.
"""
import os
import math

import glm
import numpy as np
import moderngl as mgl
from pyproj import Transformer

from .programes import carregar_programa
from dades import data_io, eclipse_data, geodesia, teselles

MAX_FORATS = 4                  # rectangles on el terreny no es dibuixa
MIDA_PEGAT = 512                # pixels del fitxer per costat del pegat dens al voltant de l'observador
TRANSICIO = 0.12                # fraccio de cada nivell (des de la vora) on l'altura passa a la del de sota
FALDILLA_GLOBUS_KM = 0.03       # les faldilles baixen 30 m per sota de la vora
COLOR_CEL = (0.62, 0.76, 0.90)  # color del fons i de la boira
UNITAT_MOSAIC = 9               # unitat de textura del mosaic d'imatges (grafics/mosaic.py)
# unitats 10, 11, 13, 14 i 15: mapes de l'eclipsi (grafics/mapes.py); 12: mapa d'ombres fi (ombres_relleu.py)
VERSIO_ATRIBUTS = 3             # atributs del globus a la cache (3: Mercator relativa a l'origen del terreny)

# overlays de l'eclipsi: nom al panell i colors (els fan servir el shader i la llegenda del panell)
OVERLAYS = ['Cap', 'Enfosquiment maxim', 'Durada de la totalitat', 'Ombres del relleu (CNIG)']
ENFOSQUIMENT_MIN = 0.90         # la rampa va de 0.90 a 1.00 (a la peninsula no baixa de 0.90)
COLORS_ENFOSQUIMENT = [(1.00, 0.95, 0.60), (1.00, 0.62, 0.20), (0.85, 0.20, 0.20), (0.35, 0.05, 0.40)]
COLOR_TOTALITAT = (0.85, 0.00, 0.85)
# durada: 5 colors repartits entre la durada minima i maxima de la franja dins de cada terreny
COLORS_DURADA = [(1.00, 0.95, 0.50), (0.50, 0.85, 0.40), (0.20, 0.70, 0.85),
                 (0.15, 0.30, 0.80), (0.35, 0.05, 0.50)]
COLORS_OMBRES = [(0.20, 0.05, 0.40), (0.90, 0.20, 0.15), (1.00, 0.75, 0.20), (0.30, 0.80, 0.40)]

def build_grid(n_cols, n_files):
    """Graella plana de n_cols x n_files vertexs amb nomes coordenades UV (0..1).
    u = est (columnes), v = sud (files; v = 0 es la vora nord, com la fila 0 de la textura)."""
    u, v = np.meshgrid(np.linspace(0, 1, n_cols), np.linspace(0, 1, n_files))
    vertices = np.dstack([u, v]).reshape(-1, 2).astype('f4')

    i = np.arange(n_files * n_cols).reshape(n_files, n_cols)
    a, b = i[:-1, :-1], i[:-1, 1:]
    c, d = i[1:, :-1], i[1:, 1:]
    indices = np.stack([a, c, b, b, c, d], axis=-1).reshape(-1).astype('i4')
    return vertices, indices


def build_skirt(n_cols, n_files):
    """Faldilles: una paret vertical a cada vora del terreny.
    Fa servir els mateixos UV que els vertexs de la vora de la graella (aixi la part de dalt
    coincideix exactament amb el terreny) i cada punt surt dues vegades:
    base = 0 (a dalt, a l'altura del terreny) i base = 1 (a baix, a la cota base)."""
    us, vs = np.linspace(0, 1, n_cols), np.linspace(0, 1, n_files)
    vores = [(us, np.zeros(n_cols)),                # nord
             (np.ones(n_files), vs),                # est
             (us[::-1], np.ones(n_cols)),           # sud
             (np.zeros(n_files), vs[::-1])]         # oest
    vertices, indices, n = [], [], 0
    for u, v in vores:
        m = len(u)
        dalt = np.column_stack([u, v, np.zeros(m)])
        baix = np.column_stack([u, v, np.ones(m)])
        vertices.append(np.stack([dalt, baix], axis=1).reshape(-1, 3))  # dalt0, baix0, dalt1, baix1...
        k = n + 2 * np.arange(m - 1)
        indices.append(np.stack([k, k + 1, k + 2, k + 2, k + 1, k + 3], axis=-1).reshape(-1))
        n += 2 * m
    return np.concatenate(vertices).astype('f4'), np.concatenate(indices).astype('i4')


def mostrejar_bilineal(alt, us, vs):
    """Altitud (m) a les UV (arrays) amb interpolacio bilineal, amb el conveni de texture(): el pixel
    k te el centre a u = (k + 0.5) / pixels."""
    files, cols = alt.shape
    c = np.clip(us * cols - 0.5, 0.0, cols - 1.0)
    f = np.clip(vs * files - 0.5, 0.0, files - 1.0)
    c0, f0 = np.minimum(c.astype(int), cols - 2), np.minimum(f.astype(int), files - 2)
    tc, tf = c - c0, f - f0
    return ((alt[f0, c0] * (1 - tc) + alt[f0, c0 + 1] * tc) * (1 - tf)
            + (alt[f0 + 1, c0] * (1 - tc) + alt[f0 + 1, c0 + 1] * tc) * tf)


def interpolar_triangles(h, finestra, us, vs):
    """Altura sobre els triangles d'una graella (la que es dibuixa): h[fila, columna] son les altures
    dels vertexs, repartits uniformement dins de finestra = (u0, v0, u1, v1). Cada cel·la a, b (a dalt)
    i c, d (a baix) es parteix pel diagonal b-c en els triangles (a, c, b) i (b, c, d), com build_grid."""
    files, cols = h.shape
    u0, v0, u1, v1 = finestra
    s = np.clip((us - u0) / (u1 - u0) * (cols - 1), 0.0, cols - 1.0)
    t = np.clip((vs - v0) / (v1 - v0) * (files - 1), 0.0, files - 1.0)
    i, j = np.minimum(s.astype(int), cols - 2), np.minimum(t.astype(int), files - 2)
    fs, ft = s - i, t - j
    ha, hb, hc, hd = h[j, i], h[j, i + 1], h[j + 1, i], h[j + 1, i + 1]
    return np.where(fs + ft <= 1.0, ha + fs * (hb - ha) + ft * (hc - ha),
                    hd + (1 - fs) * (hc - hd) + (1 - ft) * (hb - hd))


def pes_transicio(us, vs, finestra, amplada):
    """0 a la vora de la finestra i 1 a partir d'amplada (fraccio de la finestra) cap a dins."""
    u0, v0, u1, v1 = finestra
    d = np.minimum.reduce([(us - u0) / (u1 - u0), (u1 - us) / (u1 - u0), (vs - v0) / (v1 - v0), (v1 - vs) / (v1 - v0)])
    x = np.clip(d / amplada, 0.0, 1.0)
    return x * x * (3 - 2 * x)


class Terrain:
    @classmethod
    def preparar(cls, path, max_textura, max_vertexs=None):
        """Part de CPU de la construccio (llegir el MDT o la memoria cau, atributs dels vertexs), sense OpenGL: es
        pot fer en un fil. Terrain(app, path, preparat=...) hi afegeix els objectes OpenGL al fil principal
        (crear-los costa poc; llegir les dades, de 0,3 a 0,8 s per zona, i aixi el dibuix no s'atura)."""
        t = cls.__new__(cls)
        t._preparar_cpu(path, max_textura, max_vertexs)
        return t

    def __init__(self, app, path, preparat=None, max_vertexs=None):
        if preparat is not None:
            self.__dict__.update(preparat.__dict__)
        else:
            self._preparar_cpu(path, app.ctx.info['GL_MAX_TEXTURE_SIZE'], max_vertexs)
        self.app = app
        self.ctx = app.ctx
        self._crear_gpu()

    def _preparar_cpu(self, path, max_textura, max_vertexs):
        self.cami = path
        d = data_io.carregar_terreny(path, max_textura, max_vertexs or data_io.vertexs_maxims(path))
        self._d = d
        h, res_m, transform = d['alt'], d['res_m'], d['transform']
        files, cols = h.shape
        self.mida = glm.vec2(cols * res_m / 1000, files * res_m / 1000)  # (est, sud) en km
        mida_km = max(self.mida)

        # copies a la CPU per consultar altituds (camera enganxada al terreny, punt d'observacio)
        self.alt = h                        # resolucio completa
        self.alt_vertexs = d['alt_vertexs']  # la que fa servir la geometria (mitjana de blocs)
        self.costa = d['costa']             # distancia a la costa (km; mar i sense dades > 0), com tex_costa
        self.max_height = float(h.max())
        self.origen_utm = (transform.c, transform.f)  # cantonada nord-oest, en metres
        self.crs = d['crs']
        self.a_latlon = Transformer.from_crs(self.crs, 'EPSG:4326', always_xy=True)
        self.de_latlon = Transformer.from_crs('EPSG:4326', self.crs, always_xy=True)

        # rang de la rampa de durada: el de la franja dins d'aquest terreny, arrodonit a 10 s
        dur = d['ecl_efem'][..., 1][d['ecl_efem'][..., 2] > 0.5].astype('f4') if d['ecl_ombres'].size else []
        self.durada_min = 10 * math.floor(dur.min() / 10) if len(dur) else 0.0
        self.durada_max = max(10 * math.ceil(dur.max() / 10), self.durada_min + 10) if len(dur) else 120.0

        # --- geometria (CPU): graella fixa, independent de la mida del fitxer
        self.n_cols, self.n_files = d['n_cols'], d['n_files']
        # origen del terreny: el seu centre sobre l'el·lipsoide (km, ECEF, float64)
        lon_c, lat_c = self.a_latlon.transform(*self.utm_de_uv(0.5, 0.5))
        self.origen_ecef = geodesia.ecef(lat_c, lon_c, 0.0)
        self.origen_merc = np.array(teselles.mercator(lat_c, lon_c))   # Web Mercator de l'origen (float64)
        self._vertexs = self.get_vertex_data_cpu()

        self.visible = True
        self.wireframe = False
        # exageracio inicial segons l'escala: ~1.4 a 20 km, ~5 a 220 km, 10 a la peninsula
        self.exaggeration = min(10.0, max(1.0, (mida_km / 10) ** 0.5))
        self.overlay = 0             # index a OVERLAYS (0 = cap)
        self.opacitat = 0.6
        self.limits_totalitat = True
        # nivells de detall (els posa el GraphicsEngine)
        self.pare = None             # terreny menys detallat que hi ha a sota (la peninsula), o None
        self.fills = []              # terrenys mes detallats a sobre: aqui no es dibuixa (forats)
        self.pegat = None            # pegat dens al voltant del punt de detall (posar_pegat)
        self.dibuixar_mar = False    # True: el mar del fitxer es dibuixa a 0 m (si no, es veu el globus)
        self.uniforms_mapa = False   # colors i llindars dels mapes posats al programa (grafics/mapes.py)

    def _crear_gpu(self):
        """Objectes OpenGL (fil principal): textures, VBO/IBO, programa i VAO, com els objectes del repte 4."""
        d, h = self._d, self.alt
        files, cols = h.shape
        # --- textures (fila 0 = nord = v 0). Totes amb mipmaps: de lluny es fa servir la mitjana.
        self.tex_altitud = self.make_texture(h, 1, 'f4')             # R32F, metres
        self.tex_gradient = self.make_texture(d['grad'], 2, 'f2')    # RG16F, dh/dx dh/dz
        self.tex_costa = self.make_texture(d['costa'], 1, 'f2')      # R16F, km (mar > 0)
        # overlays de l'eclipsi (mateixa extensio que el terreny, menys resolucio): si no hi ha
        # dades, textures d'1 pixel buides (el shader no hi dibuixa res)
        efem, ombres = d['ecl_efem'], d['ecl_ombres']
        if ombres.size == 0:
            efem, ombres = np.zeros((1, 1, 4), 'f2'), np.full((1, 1), eclipse_data.SENSE_DADES, 'u1')
        self.tex_eclipsi = self.make_texture(efem, 4, 'f2')          # RGBA16F: enfosq, durada, franja, valid
        # classes d'ombres: NEAREST i sense mipmaps (barrejar classes no te sentit)
        self.tex_ombres = self.ctx.texture((ombres.shape[1], ombres.shape[0]), 1, ombres.tobytes(),
                                           dtype='f1', alignment=1)
        self.tex_ombres.repeat_x = self.tex_ombres.repeat_y = False
        self.tex_ombres.filter = (mgl.NEAREST, mgl.NEAREST)
        # les dades de les textures ja son a la GPU: la CPU nomes guarda les que consulta (alt, costa...)
        self._d = None

        # --- objecte OpenGL, com els del repte 4: VBO/IBO + shader program + VAO + m_model
        self.vbo, self.ibo, self.vbo_faldilla, self.ibo_faldilla = self.get_vbo()
        self.shader_program = self.get_shader_program()
        self.vao, self.vao_faldilla = self.get_vao()
        self.m_model = self.get_model_matrix()
        print(f"Textures {cols}x{files} px, graella {self.n_cols}x{self.n_files} vertexs, "
              f"{self.n_triangles} triangles (amb faldilles), altitud max {self.max_height:.0f} m")
        # sense mapa, textures d'1 pixel lligades a les unitats (el controlador no avisa de samplers buits)
        self.tex_buida = self.ctx.texture((1, 1), 3, bytes((128, 128, 128)))
        self.on_init()

    # ------------------------------------------------------------ objecte OpenGL

    def get_vertex_data(self):
        """Graella i faldilles: (vertexs, indexs) de cadascuna."""
        return build_grid(self.n_cols, self.n_files), build_skirt(self.n_cols, self.n_files)

    def get_vertex_data_cpu(self):
        """Vertexs de la graella i de les faldilles amb els atributs del globus i les altures (CPU, sense OpenGL)."""
        (vertices, indices), (vertices_f, indices_f) = self.get_vertex_data()
        self.n_triangles = (len(indices) + len(indices_f)) // 3
        # cada vertex porta, a mes de la UV, la seva posicio sobre l'el·lipsoide, la vertical i la
        # direccio de les columnes (9 floats mes)
        g, g_f = self.atributs_globus(vertices[:, 0], vertices[:, 1]), self.atributs_globus(vertices_f[:, 0], vertices_f[:, 1])
        vertices_g = np.hstack([vertices, g]).astype('f4')
        vertices_fg = np.hstack([vertices_f, g_f]).astype('f4')
        # altura de cada vertex (m), calculada a la CPU: la mitjana per blocs del fitxer als vertexs. Va en un buffer
        # a part perque la transicio amb el pare pot canviar quan canvia el pegat del pare.
        self.finestra = (0.0, 0.0, 1.0, 1.0)
        self.h_graella_original = np.maximum(mostrejar_bilineal(
            self.alt_vertexs, vertices[:, 0], vertices[:, 1]), 0.0).reshape(self.n_files, self.n_cols)
        self.h_graella = self.h_graella_original.copy()
        self.uv_faldilla = vertices_f[:, :2]
        return vertices_g, indices, vertices_fg, indices_f

    def get_vbo(self):
        vertices, indices, vertices_f, indices_f = self._vertexs
        self._vertexs = None
        self.vbo_h = self.ctx.buffer(self.h_graella.astype('f4'))
        self.vbo_h_faldilla = self.ctx.buffer(reserve=len(vertices_f) * 4)
        self.vbo_h_faldilla.write(self.alcades_faldilla(self.h_graella, self.finestra, self.uv_faldilla))
        return (self.ctx.buffer(vertices), self.ctx.buffer(indices),
                self.ctx.buffer(vertices_f), self.ctx.buffer(indices_f))

    @staticmethod
    def alcades_faldilla(h, finestra, uv):
        """Altura (m) dels vertexs de les faldilles: la de la vora de la graella al mateix punt."""
        return np.maximum(interpolar_triangles(h, finestra, uv[:, 0], uv[:, 1]), 0.0).astype('f4').tobytes()

    def get_vao(self):
        # la graella porta in_uv i els atributs del globus: in_base hi val 0 (valor per defecte d'un
        # atribut sense buffer)
        g = ' 3f 3f 3f 2f'
        noms_g = ('in_offset', 'in_amunt', 'in_tx', 'in_merc')
        h, h_f = [(self.vbo_h, '1f', 'in_h')], [(self.vbo_h_faldilla, '1f', 'in_h')]
        vao = self.ctx.vertex_array(self.shader_program, [(self.vbo, '2f' + g, 'in_uv', *noms_g)] + h,
                                    index_buffer=self.ibo)
        vao_faldilla = self.ctx.vertex_array(
            self.shader_program, [(self.vbo_faldilla, '2f 1f' + g, 'in_uv', 'in_base', *noms_g)] + h_f,
            index_buffer=self.ibo_faldilla)
        return vao, vao_faldilla

    def utm_de_uv(self, u, v):
        """UV del terreny (0..1) -> coordenades UTM (m): u cap a l'est, v cap al sud des de la cantonada nord-oest."""
        return (self.origen_utm[0] + u * self.mida.x * 1000, self.origen_utm[1] - v * self.mida.y * 1000)

    def atributs_globus(self, us, vs, desar=True, a_latlon=None):
        """Per a cada UV: posicio sobre l'el·lipsoide relativa a l'origen (km), vertical del lloc i
        direccio de les columnes (cap on creix u), en ECEF; i la coordenada Web Mercator (dades/teselles.py) per
        al mosaic d'imatges, relativa a la de l'origen del terreny: es un nombre petit, que el float32 guarda amb
        precisio (~1 mm), i el shader hi resta la de la camera, tambe relativa a l'origen (render). Es desa a data/cache/<nom>.globus_<n>.npz
        (el pegat, que canvia amb l'observador, no: desar=False)."""
        nom = os.path.splitext(os.path.basename(self.cami))[0]
        cache = os.path.join(data_io.DIR_CACHE, f'{nom}.globus{VERSIO_ATRIBUTS}_{len(us)}_{self.n_cols}x{self.n_files}.npz')
        if desar and os.path.exists(cache) and os.path.getmtime(cache) > os.path.getmtime(self.cami):
            with np.load(cache) as z:
                return z['g']
        a_latlon = a_latlon or self.a_latlon     # des d'un altre fil, un Transformer propi (pyproj no es segur entre fils)

        def ecef_de_uv(u, v):
            lon, lat = a_latlon.transform(*self.utm_de_uv(u, v))
            return geodesia.ecef(lat, lon, 0.0), lat, lon
        p, lat, lon = ecef_de_uv(us, vs)
        du = 0.5 / self.n_cols
        tx = ecef_de_uv(us + du, vs)[0] - ecef_de_uv(us - du, vs)[0]
        tx /= np.linalg.norm(tx, axis=1, keepdims=True)
        fi, la = np.radians(lat), np.radians(lon)
        amunt = np.stack([np.cos(fi) * np.cos(la), np.cos(fi) * np.sin(la), np.sin(fi)], axis=1)
        mx, my = teselles.mercator(lat, lon)
        merc = np.stack([mx, my], axis=1) - self.origen_merc
        g = np.hstack([p - self.origen_ecef, amunt, tx, merc]).astype('f4')
        if desar:
            os.makedirs(data_io.DIR_CACHE, exist_ok=True)
            np.savez(cache, g=g)
        return g

    def get_shader_program(self):
        # el shader viu a grafics/shaders/terrain.vert i .frag (editable sense tocar Python)
        return carregar_programa(self.ctx, 'terrain')

    def get_model_matrix(self):
        return glm.mat4()

    def on_init(self):
        """Uniforms que no canvien. m_proj i m_view les escriu la camera (com set_camera al repte 4)."""
        sp = self.shader_program
        sp['tex_altitud'].value, sp['tex_gradient'].value, sp['tex_costa'].value = 0, 1, 2
        sp['tex_eclipsi'].value, sp['tex_ombres'].value = 3, 4
        sp['enfosquiment_min'].value = ENFOSQUIMENT_MIN
        sp['colors_enfosquiment'].write(np.array(COLORS_ENFOSQUIMENT, 'f4').tobytes())
        sp['color_totalitat'].value = COLOR_TOTALITAT
        sp['durada_min'].value, sp['durada_max'].value = self.durada_min, self.durada_max
        sp['colors_durada'].write(np.array(COLORS_DURADA, 'f4').tobytes())
        sp['colors_ombres'].write(np.array(COLORS_OMBRES, 'f4').tobytes())
        sp['m_model'].write(self.m_model)
        sp['escala_mar'].value = 0.03 * max(self.mida)  # a aquesta distancia de la costa el mar ja es fosc
        sp['n_forats'].value = 0

    # ------------------------------------------------------------ consultes a la CPU

    def latlon_a_uv(self, lat, lon):
        """(u, v) d'un punt geografic dins d'aquest terreny (pot quedar fora de 0..1)."""
        return self.uv_de_utm(*self.de_latlon.transform(lon, lat))

    def conte(self, lat, lon, marge=0.0):
        u, v = self.latlon_a_uv(lat, lon)
        return marge <= u <= 1 - marge and marge <= v <= 1 - marge

    def es_terra(self, lat, lon):
        """True si al punt hi ha terra dibuixada: la mateixa mascara que fa servir el shader (tex_costa <= 0);
        el mar i les zones sense dades (Portugal, Franca) no ho son. False si el punt es fora del terreny."""
        u, v = self.latlon_a_uv(lat, lon)
        if not (0 <= u <= 1 and 0 <= v <= 1):
            return False
        files, cols = self.costa.shape
        return bool(self.costa[min(int(v * files), files - 1), min(int(u * cols), cols - 1)] <= 0)

    def altitud_latlon(self, lat, lon):
        """Altitud (m, el mar a 0, sense l'exageracio) de la superficie dibuixada en un punt geografic: la dels
        triangles (graella o pegat, amb les transicions). None si el punt es fora del terreny."""
        u, v = self.latlon_a_uv(lat, lon)
        if not (0 <= u <= 1 and 0 <= v <= 1):
            return None
        return float(self.alcada_dibuixada_uv(np.array([u]), np.array([v]))[0])

    # ------------------------------------------------------------ nivells de detall

    def uv_a(self, altre, us, vs):
        """UV d'aquest terreny -> UV d'un altre terreny del mateix CRS (passant per UTM)."""
        assert self.crs == altre.crs, 'els nivells de detall han de tenir el mateix CRS'
        return altre.uv_de_utm(*self.utm_de_uv(us, vs))

    def rectangle_a(self, altre):
        """Rectangle (u0, v0, u1, v1) que ocupa aquest terreny sencer en UV d'un altre terreny."""
        u0, v0 = self.uv_a(altre, 0.0, 0.0)
        u1, v1 = self.uv_a(altre, 1.0, 1.0)
        return (u0, v0, u1, v1)

    def alcada_dibuixada_uv(self, us, vs):
        """Altura (m, sense exageracio) dels triangles que es dibuixen a les UV donades (arrays):
        el pegat si el punt hi es, si no la graella general (amb la transicio cap al pare)."""
        h = interpolar_triangles(self.h_graella, self.finestra, us, vs)
        if self.pegat is not None:
            u0, v0, u1, v1 = self.pegat['finestra']
            dins = (us >= u0) & (us <= u1) & (vs >= v0) & (vs <= v1)
            if dins.any():
                h[dins] = interpolar_triangles(self.pegat['h'], self.pegat['finestra'], us[dins], vs[dins])
        return h

    def actualitzar_transicio(self):
        """Altures de la graella general: a la franja de la vora passen suaument a les de la
        superficie dibuixada del pare (no hi ha esglao entre nivells). Cal tornar-ho a fer quan el pare
        canvia el seu pegat."""
        h = self.h_graella_original
        if self.pare is not None:
            us, vs = np.meshgrid(np.linspace(0, 1, self.n_cols), np.linspace(0, 1, self.n_files))
            w = pes_transicio(us, vs, (0.0, 0.0, 1.0, 1.0), TRANSICIO)
            franja = w < 1.0
            hp = self.pare.alcada_dibuixada_uv(*self.uv_a(self.pare, us[franja], vs[franja]))
            h = h.copy()
            h[franja] = hp + w[franja] * (h[franja] - hp)
        self.h_graella = h
        self.vbo_h.write(h.astype('f4').tobytes())
        self.vbo_h_faldilla.write(self.alcades_faldilla(h, self.finestra, self.uv_faldilla))

    def posar_pegat(self, lat, lon):
        """Pegat dens al voltant del punt (lat, lon): MIDA_PEGAT x MIDA_PEGAT vertexs, un al centre de
        cada pixel del fitxer (el detall complet del MDT). A la vora, l'altura passa a la de la graella
        general. Si el punt es fora del terreny, el treu."""
        self.aplicar_pegat(self.calcular_pegat(lat, lon))

    def calcular_pegat(self, lat, lon, fil=False):
        """La part de CPU del pegat (vertexs, atributs i altures), sense OpenGL; None si el punt es fora del terreny.
        fil=True: des d'un fil (fa servir Transformers propis). aplicar_pegat el puja a la GPU."""
        de_latlon = Transformer.from_crs('EPSG:4326', self.crs, always_xy=True) if fil else self.de_latlon
        a_latlon = Transformer.from_crs(self.crs, 'EPSG:4326', always_xy=True) if fil else self.a_latlon
        u, v = self.uv_de_utm(*de_latlon.transform(lon, lat))
        if not (0 <= u <= 1 and 0 <= v <= 1):
            return None
        files, cols = self.alt.shape
        n_c, n_f = min(MIDA_PEGAT, cols), min(MIDA_PEGAT, files)
        c0 = int(min(max(round(u * cols - n_c / 2), 0), cols - n_c))
        f0 = int(min(max(round(v * files - n_f / 2), 0), files - n_f))
        finestra = ((c0 + 0.5) / cols, (f0 + 0.5) / files, (c0 + n_c - 0.5) / cols, (f0 + n_f - 0.5) / files)
        u0, v0, u1, v1 = finestra
        (vertexs, index), (vertexs_f, index_f) = build_grid(n_c, n_f), build_skirt(n_c, n_f)
        for vv in (vertexs, vertexs_f):   # UV de 0..1 a la finestra
            vv[:, 0] = u0 + vv[:, 0] * (u1 - u0)
            vv[:, 1] = v0 + vv[:, 1] * (v1 - v0)
        us, vs = vertexs[:, 0].astype(float), vertexs[:, 1].astype(float)
        fi = np.maximum(self.alt[f0:f0 + n_f, c0:c0 + n_c], 0.0).reshape(-1)
        base = interpolar_triangles(self.h_graella, self.finestra, us, vs)
        w = pes_transicio(us, vs, finestra, TRANSICIO)
        h = (base + w * (fi - base)).reshape(n_f, n_c)
        g = self.atributs_globus(us, vs, desar=False, a_latlon=a_latlon)
        g_f = self.atributs_globus(vertexs_f[:, 0], vertexs_f[:, 1], desar=False, a_latlon=a_latlon)
        return dict(finestra=finestra, h=h, centre=(lat, lon), h_graella=self.h_graella,
                    vbo=np.hstack([vertexs, g]).astype('f4'), vbo_f=np.hstack([vertexs_f, g_f]).astype('f4'),
                    h_f=self.alcades_faldilla(h, finestra, vertexs_f[:, :2]), index=index, index_f=index_f)

    def aplicar_pegat(self, p):
        """Puja a la GPU un pegat de calcular_pegat (o el treu si es None). Si mentrestant la graella general ha
        canviat (transicio amb el pare), les altures de la vora es tornen a calcular."""
        self.treure_pegat()
        if p is None:
            return
        if p['h_graella'] is not self.h_graella:
            # la graella ha canviat mentre es calculava el pegat: la vora ha de passar a l'altura nova
            u0, v0, u1, v1 = p['finestra']
            n_f, n_c = p['h'].shape
            us, vs = (c.ravel() for c in np.meshgrid(np.linspace(u0, u1, n_c), np.linspace(v0, v1, n_f)))
            files, cols = self.alt.shape
            c0, f0 = int(round(u0 * cols - 0.5)), int(round(v0 * files - 0.5))
            fi = np.maximum(self.alt[f0:f0 + n_f, c0:c0 + n_c], 0.0).reshape(-1)
            base = interpolar_triangles(self.h_graella, self.finestra, us, vs)
            w = pes_transicio(us, vs, p['finestra'], TRANSICIO)
            p['h'] = (base + w * (fi - base)).reshape(n_f, n_c)
            p['h_f'] = self.alcades_faldilla(p['h'], p['finestra'], p['vbo_f'][:, :2])
        vbo, vbo_f = self.ctx.buffer(p['vbo']), self.ctx.buffer(p['vbo_f'])
        vbo_h, vbo_h_f = self.ctx.buffer(p['h'].astype('f4')), self.ctx.buffer(p['h_f'])
        ibo, ibo_f = self.ctx.buffer(p['index']), self.ctx.buffer(p['index_f'])
        sp, g3 = self.shader_program, '2f 3f 3f 3f 2f'
        vao = self.ctx.vertex_array(sp, [(vbo, g3, 'in_uv', 'in_offset', 'in_amunt', 'in_tx', 'in_merc'),
                                         (vbo_h, '1f', 'in_h')], index_buffer=ibo)
        vao_f = self.ctx.vertex_array(sp, [(vbo_f, '2f 1f 3f 3f 3f 2f', 'in_uv', 'in_base', 'in_offset', 'in_amunt',
                                            'in_tx', 'in_merc'),
                                           (vbo_h_f, '1f', 'in_h')], index_buffer=ibo_f)
        self.pegat = dict(finestra=p['finestra'], h=p['h'], centre=p['centre'], vao=vao, vao_faldilla=vao_f,
                          uv_faldilla=p['vbo_f'][:, :2], recursos=(vao, vao_f, vbo, vbo_f, vbo_h, vbo_h_f, ibo, ibo_f))

    def reajustar_pegat(self):
        """Despres de canviar la graella general (actualitzar_transicio), les altures de la vora del pegat passen a
        la graella nova (nomes les altures: la posicio del pegat no canvia)."""
        if self.pegat is None:
            return
        u0, v0, u1, v1 = self.pegat['finestra']
        n_f, n_c = self.pegat['h'].shape
        us, vs = (c.ravel() for c in np.meshgrid(np.linspace(u0, u1, n_c), np.linspace(v0, v1, n_f)))
        files, cols = self.alt.shape
        c0, f0 = int(round(u0 * cols - 0.5)), int(round(v0 * files - 0.5))
        fi = np.maximum(self.alt[f0:f0 + n_f, c0:c0 + n_c], 0.0).reshape(-1)
        base = interpolar_triangles(self.h_graella, self.finestra, us, vs)
        w = pes_transicio(us, vs, self.pegat['finestra'], TRANSICIO)
        h = (base + w * (fi - base)).reshape(n_f, n_c)
        self.pegat['h'] = h
        vbo_h, vbo_h_f = self.pegat['recursos'][4], self.pegat['recursos'][5]
        vbo_h.write(h.astype('f4').tobytes())
        vbo_h_f.write(self.alcades_faldilla(h, self.pegat['finestra'], self.pegat['uv_faldilla']))

    def treure_pegat(self):
        if self.pegat is not None:
            for obj in self.pegat['recursos']:
                obj.release()
            self.pegat = None

    def uv_de_utm(self, x_utm, y_utm):
        """Coordenades UTM (m) -> (u, v) del terreny (0..1 dins del terreny)."""
        return ((x_utm - self.origen_utm[0]) / (self.mida.x * 1000),
                (self.origen_utm[1] - y_utm) / (self.mida.y * 1000))

    def make_texture(self, dades, components, dtype):
        files, cols = dades.shape[:2]
        tex = self.ctx.texture((cols, files), components, dades.tobytes(), dtype=dtype, alignment=1)
        tex.repeat_x = tex.repeat_y = False  # clamp to edge
        tex.build_mipmaps()
        tex.filter = (mgl.LINEAR_MIPMAP_LINEAR, mgl.LINEAR)
        return tex

    def render(self):
        """Dibuix sobre la Terra: tot relatiu a la camera (app.camera.posicio, ECEF en float64)."""
        if not self.visible:
            return
        app, sp = self.app, self.shader_program
        rel = app.camera.posicio
        sp['m_model'].write(glm.translate(glm.vec3(*(self.origen_ecef - rel))))
        sp['cam_pos'].write(glm.vec3(0.0))
        sp['coef_log'].value = app.coef_log
        sp['sol_rel'].write(glm.vec3(*(app.sol_ecef - rel)))
        sp['lluna_rel'].write(glm.vec3(*(app.lluna_ecef - rel)))
        sp['radi_sol'].value, sp['radi_lluna'].value = app.radi_sol_km, app.radi_lluna_km
        sp['exaggeration'].value = self.exaggeration
        sp['alcada_camera'].value, sp['boira_terra'].value = app.alcada_camera_km, app.boira_terra
        sp['boira_sol'].value, sp['boira_contra'].value = app.boira_sol, app.boira_contra
        sp['sol_horitzontal'].write(app.sol_horitzontal)
        sp['amunt_camera'].write(app.amunt_camera)
        sp['dibuixar_mar'].value = self.dibuixar_mar
        sp['cam_ecef'].write(glm.vec3(*rel))
        sp['atmosfera'].value = app.atmosfera
        sp['ressaltar_ombra'].value = app.ressaltar_ombra
        app.terra.textura.use(5)
        sp['tex_terra'].value = 5
        app.ombres.aplicar(sp, self)   # ombres del relleu (nomes les rep la zona de 5 m)
        app.mosaic.aplicar(sp, UNITAT_MOSAIC)   # fotografia aeria (PNOA / Sentinel-2) com a color del terra
        sp['cam_merc'].value = tuple(np.array(app.mosaic.cam_merc) - self.origen_merc)   # en float64, i petita
        sp['profunditat_faldilla'].value = FALDILLA_GLOBUS_KM
        for i, tex in enumerate((self.tex_altitud, self.tex_gradient, self.tex_costa, self.tex_eclipsi, self.tex_ombres)):
            tex.use(i)
        sp['overlay'].value = self.overlay
        sp['opacitat'].value = self.opacitat
        sp['limits_totalitat'].value = self.limits_totalitat
        # mapes de l'eclipsi: el mateix per a tots els terrenys (les peces no depenen del terreny que es dibuixa)
        mapes = getattr(app, 'mapes', None)
        if mapes is not None:
            if not self.uniforms_mapa:
                mapes.uniforms_fixos(sp)
                self.uniforms_mapa = True
            mapes.aplicar(sp, self)
        elif 'mapa' in sp:
            sp['mapa'].value = 0
        self.ctx.wireframe = self.wireframe
        # forats: on hi ha un terreny mes detallat (fills) no es dibuixa; la graella general tampoc
        # dins del pegat, que es dibuixa a continuacio
        forats = [f.rectangle_a(self) for f in self.fills if f.visible]
        nivells = [(self.vao, self.vao_faldilla, forats + ([self.pegat['finestra']] if self.pegat else []))]
        if self.pegat is not None:
            nivells.append((self.pegat['vao'], self.pegat['vao_faldilla'], forats))
        for vao, vao_faldilla, rects in nivells:
            rects = rects[:MAX_FORATS]
            sp['n_forats'].value = len(rects)
            sp['forats'].write(np.array(rects + [(0, 0, 0, 0)] * (MAX_FORATS - len(rects)), dtype='f4').tobytes())
            sp['es_faldilla'].value = False
            vao.render()
            sp['es_faldilla'].value = True
            vao_faldilla.render()
        self.ctx.wireframe = False

    def destroy(self):
        self.treure_pegat()
        objectes = [self.vbo, self.ibo, self.vao, self.vbo_faldilla, self.ibo_faldilla, self.vao_faldilla,
                    self.shader_program, self.tex_altitud, self.tex_gradient, self.tex_costa, self.tex_eclipsi,
                    self.tex_ombres, self.tex_buida, self.vbo_h, self.vbo_h_faldilla]
        for obj in objectes:
            obj.release()
