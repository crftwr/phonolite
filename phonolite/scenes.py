"""The pictures the sound visualizer can show: a render graph each, fed by the
same numbers (visual.Visualizer).

In all of them a sound is made in one place, the hole or the middle, and moves
away from it with the music, so what lies further off was heard earlier:

    TUNNEL   a flight through a tunnel of glowing threads, a ridge a track
    COLONY   a living thing, an arm a track, that sheds cells
    INK      eight dyes let into turning water
    MANDALA  a kaleidoscope of light

To add one: write it over FRAME, whose block says all there is to know, and
name it in SCENES. The Android build translates what is in SCENES.
"""

from __future__ import annotations

from puikit import Scene
from puikit import gpu
from puikit.gpu import graph as g

LONG_AGO = 9.0          # seconds: a hit that shows no more
SLOTS = 16              # of the past, each as loud as the tracks were in it
SLOTS_A_BEAT = 4
WALLS = tuple(f"wall{i}" for i in range(8))

# What every shader starts with.
FRAME = """#version 450
layout(std140, set = 0, binding = 0) uniform Frame {
    // How loud the tracks were, a column a slot: tracks 1-4 in the first four,
    // 5-8 in the others. Slot n is column n % 16. heard() reads it.
    mat4 wall0; mat4 wall1; mat4 wall2; mat4 wall3;
    mat4 wall4; mat4 wall5; mat4 wall6; mat4 wall7;
    vec4 drums;         // since the kick, since the one before it (s), snare, hat
    vec2 size;          // pixels
    float slot;         // the slot being heard, and how far into it: the clock
    float sparks;       // the hats so far
};
const float TAU = 6.2831853;

float hash(vec2 p) {
    vec3 q = fract(vec3(p.xyx) * 0.1031);
    q += dot(q, q.yzx + 33.33);
    return fract((q.x + q.y) * q.z);
}

float column(int track, int n) {
    int k = n / 4 + (track < 4 ? 0 : 4);
    vec4 v = k < 4 ? (k < 2 ? (k == 0 ? wall0 : wall1) : (k == 2 ? wall2 : wall3))[n % 4]
                   : (k < 6 ? (k == 4 ? wall4 : wall5) : (k == 6 ? wall6 : wall7))[n % 4];
    return v[track % 4];
}

// How loud a track (0-7) was some slots ago, 0..1.
float heard(int track, float ago) {
    float at = slot - clamp(ago, 0.0, 14.0) - 0.5;
    float n = floor(at), a = column(track, int(mod(n, 16.0)));
    float b = n + 1.0 > slot ? a : column(track, int(mod(n + 1.0, 16.0)));
    return mix(a, b, smoothstep(0.0, 1.0, at - n));
}

// A cheap smooth noise, about -1..1, and three octaves of it.
float gyroid(vec3 p) { return dot(sin(p), cos(p.yzx * 1.13)) * 0.6; }
float smoke(vec3 p) {
    float a = gyroid(p);
    p = p.zxy * 2.03 + a * 0.6;
    float b = gyroid(p);
    return a * 0.55 + b * 0.30 + gyroid(p.yzx * 2.1 + b) * 0.15;
}

#ifndef VERTEX
vec3 finish(vec3 c) {
    c = 1.0 - exp(-max(c, 0.0) * 1.35);
    return c + (hash(gl_FragCoord.xy) - 0.5) / 255.0;     // no banding in the dark
}
#endif
"""

# A triangle over the whole screen: the vertex half of a picture drawn in one go.
COVER = """
#ifdef VERTEX
layout(location = 0) out vec2 uv;
void main() {
    uv = vec2(float((gl_VertexIndex << 1) & 2), float(gl_VertexIndex & 2));
    gl_Position = vec4(uv.x * 2.0 - 1.0, 1.0 - uv.y * 2.0, 0.0, 1.0);
}
#else
layout(location = 0) in vec2 uv;
layout(location = 0) out vec4 color;
"""

TUNNEL = FRAME + COVER + """
const float FAR = 5.2;          // the hole, seen from 0; the wall is about 1 away from the axis
const float SLOT = 0.30;        // a slot's length
const float THREAD = 0.10;      // from one thread to the next

// The track whose eighth of the wall this pixel looks at. The way out from the
// eye stays in one eighth, so this is read once.
float loud[16];

void listen(float track) {
    int t = int(track);
    mat4 w[4];
    if (t < 4) { w[0] = wall0; w[1] = wall1; w[2] = wall2; w[3] = wall3; }
    else { w[0] = wall4; w[1] = wall5; w[2] = wall6; w[3] = wall7; t -= 4; }
    for (int i = 0; i < 16; i++) loud[i] = w[i / 4][i % 4][t];
}

float loudness(float z) {
    float at = min(slot, slot + (z - FAR) / SLOT) - 0.5;
    float n = floor(at);
    int i = int(mod(n, 16.0));
    float a = loud[i], b = n + 1.0 > slot ? a : loud[(i + 1) % 16];
    return mix(a, b, smoothstep(0.0, 1.0, at - n));
}

// A ridge's shape across its eighth: 0 at both sides, 1 at its top.
float ridge(float turn, float s) {
    float u = fract(turn) * 2.0 - 1.0;
    u += 0.38 * sin(s * 1.1 + mod(floor(turn), 8.0) * 2.4) * (1.0 - u * u);
    float b = max(0.0, 1.0 - u * u);
    return b * b * b;
}

// How far the wall is from the axis.
float wall(float ang, float turn, float z) {
    float s = z + slot * SLOT;
    float r = 1.02 + 0.15 * sin(2.0 * ang + s * 0.55) + 0.10 * sin(3.0 * ang - s * 0.95 + 1.0)
            + 0.055 * sin(7.0 * ang + s * 1.7 + 2.0 * sin(s * 0.6)) + 0.03 * sin(13.0 * ang - s * 2.9);
    r *= 1.0 - 0.60 * smoothstep(0.3, 2.0, z) * loudness(z) * ridge(turn, s);
    float open = exp(-drums.x * 6.0) * smoothstep(FAR - 2.2, FAR, z);
    return r * (1.0 + 0.30 * open);
}

// How far the way out through p is past the wall at z: 0 on it.
float past(vec2 p, float z) {
    float ang = atan(p.y, p.x);
    return z * length(p) - wall(ang, ang / TAU * 8.0 + 4.25, z);
}

void main() {
    vec2 p = (uv - 0.5) * vec2(size.x / size.y, 1.0);
    p.x *= 0.86;
    p += 0.022 * vec2(sin(slot * 0.11), cos(slot * 0.083));
    float r = max(length(p), 0.001), ang = atan(p.y, p.x), turn = ang / TAU * 8.0 + 4.25;
    listen(mod(floor(turn), 8.0));

    // The first place the way out meets the wall.
    float z0 = min(0.25 / r, FAR), z1 = min(1.80 / r, FAR), z = z0, step_ = (z1 - z0) / 36.0;
    bool hit = false;
    for (int i = 0; i < 36; i++) {
        z += step_;
        if (z * r > wall(ang, turn, z)) { hit = true; break; }
    }
    vec3 c = vec3(0.0);
    float rim = wall(ang, turn, FAR) / FAR;             // the hole's edge
    float beat = exp(-drums.x * 5.0);
    if (hit) {
        float a = z - step_, b = z;
        for (int i = 0; i < 5; i++) {
            z = 0.5 * (a + b);
            if (z * r > wall(ang, turn, z)) b = z; else a = z;
        }
        z -= past(p, z) * 0.004 / max(past(p, z + 0.004) - past(p, z), 0.0004);
        z = clamp(z, a, b);
        float s = z + slot * SLOT;
        // How fast the depth changes across the screen: as F(p, z) = 0 there.
        float e = 0.5 / size.y, f = past(p, z);
        vec2 dp = vec2(past(p + vec2(e, 0.0), z) - f, past(p + vec2(0.0, e), z) - f) / e;
        float dz = (past(p, z + 0.004) - f) / 0.004;
        float pixel = length(dp) / max(abs(dz), 0.02) / size.y / THREAD;     // threads a pixel

        float phase = s / THREAD + drums.z * 0.45 * sin(ang * 23.0 + s * 9.0);
        float n = floor(phase), x = phase - n - 0.5;
        float width = max(0.10, 0.65 * pixel);
        float line = 1.0 - smoothstep(width - 0.6 * pixel, width + 0.9 * pixel, abs(x));
        // Close by, a thread is a dark cord lit along the side to the hole.
        float near = 1.0 - smoothstep(0.012, 0.05, pixel);
        float lit = mix(1.0, smoothstep(-0.4, 1.0, x / width), near);
        float fill = clamp(1.3 - pixel, 0.55, 1.0);      // where they run together
        float glow = exp(-abs(x) * 6.0) * 0.26;

        float deep = z / FAR, top = loudness(z) * ridge(turn, s);
        float drift = 0.5 + 0.5 * sin(ang * 2.0 + s * 0.8 + 1.3 * sin(s * 0.37));
        vec3 hue = mix(vec3(0.05, 0.10, 0.75), vec3(0.30, 0.10, 1.0), smoothstep(0.15, 0.5, deep));
        hue = mix(hue, vec3(0.85, 0.26, 1.0), smoothstep(0.40, 0.8, deep) * (0.35 + 0.65 * drift));
        hue = mix(hue, vec3(0.10, 0.45, 0.95), (1.0 - drift) * 0.7 * (1.0 - 0.7 * deep));
        hue = mix(hue, vec3(1.0, 0.46, 0.86), clamp(top * 1.3, 0.0, 0.85));
        hue = mix(hue, vec3(1.0, 0.86, 1.0), smoothstep(0.72, 1.0, deep) * 0.9);

        // The kick's light, on its way up the tunnel.
        float w0 = (z - FAR + drums.x * 6.5) / 0.55, w1 = (z - FAR + drums.y * 6.5) / 0.55;
        float wave = exp(-w0 * w0 - drums.x * 1.6) + exp(-w1 * w1 - drums.y * 1.6);
        float power = 0.42 + 1.1 * deep * deep + 1.6 * top + 1.5 * wave + 0.9 * drums.z * drift;
        float uneven = 0.65 + 0.35 * sin(ang * 5.0 + n * 1.7);
        c = hue * (line * lit * fill + glow) * power * uneven * 1.5;
        c += vec3(0.8, 0.8, 1.0) * line * lit * wave * 0.35;

        float cell = floor(ang * 26.0), along = fract(ang * 26.0) - 0.5;
        c += vec3(0.7, 0.95, 1.0) * line * step(0.93, hash(vec2(cell + sparks * 7.0, n))) * drums.w * 2.2 * exp(-along * along * 22.0);
        c += vec3(1.0, 0.75, 1.0) * exp(-abs(r - rim) / rim * 16.0) * (0.5 + 0.9 * beat);
    } else {
        // The hole: black, but for the edge's light.
        c = vec3(0.70, 0.35, 1.0) * exp(-abs(rim - r) / rim * 26.0) * (0.55 + 0.9 * beat);
    }
    color = vec4(finish(c), 1.0);
}
#endif
"""

# The body is a ball of BODY x BODY squares a side of a cube, pushed out and in;
# around it, CELLS of the cells it sheds, each a disc shaded as a ball.
BODY = 40
CELLS = 7000

COLONY = FRAME + """
const float BODY = """ + f"{BODY}.0" + """;

vec3 spin(vec3 p) {
    float a = slot * 0.045, b = 0.35 + 0.25 * sin(slot * 0.021);
    p.xz = mat2(cos(a), -sin(a), sin(a), cos(a)) * p.xz;
    p.yz = mat2(cos(b), -sin(b), sin(b), cos(b)) * p.yz;
    return p;
}

// Onto the screen: the eye 4.4 from the middle.
vec4 view(vec3 p) {
    float w = 4.4 - p.z;
    return vec4(p.x * 3.1 * size.y / size.x, p.y * 3.1, (w - 1.5) / 6.0 * w, w);
}

// The track that has this direction, an eighth of the ball each, and how near
// the middle of its eighth it is: 0 where it meets the next.
int track(vec3 d) { return (d.x > 0.0 ? 1 : 0) + (d.y > 0.0 ? 2 : 0) + (d.z > 0.0 ? 4 : 0); }
float middle(vec3 d) { return pow(min(1.0, abs(d.x * d.y * d.z) * 5.196), 0.75); }

// How far out the body reaches this way.
float reach(vec3 d) {
    vec3 q = d * 2.3 + vec3(0.0, slot * 0.035, slot * 0.02);
    float fold = 1.0 - abs(gyroid(q + 0.7 * sin(q.zxy * 1.3)));
    float r = 0.50 + 0.34 * fold * fold + 0.07 * gyroid(d * 7.0 + slot * 0.05);
    r *= 1.0 + 0.85 * heard(track(d), 0.0) * middle(d);
    return r * (1.0 + 0.16 * exp(-drums.x * 7.0));
}

vec3 tint(float far) {           // from the body out: green, amber, coral, violet
    vec3 c = mix(vec3(0.16, 0.95, 0.30), vec3(0.86, 0.80, 0.16), smoothstep(0.0, 0.30, far));
    c = mix(c, vec3(1.0, 0.36, 0.20), smoothstep(0.22, 0.55, far));
    return mix(c, vec3(0.90, 0.16, 0.62), smoothstep(0.5, 0.95, far));
}

#ifdef VERTEX
vec2 corner(int i) { return vec2(i == 1 || i == 2 || i == 4 ? 1.0 : 0.0, i == 2 || i == 4 || i == 5 ? 1.0 : 0.0); }
#endif

#ifdef BODY_PART
#ifdef VERTEX
layout(location = 0) out vec3 at;
layout(location = 1) out vec3 normal;
layout(location = 2) out vec3 dir;
vec3 onto(vec2 f, int side) {
    vec2 q = tan(f * 0.7854);
    vec3 d = side < 2 ? vec3(1.0, q) : side < 4 ? vec3(q.y, 1.0, q.x) : vec3(q, 1.0);
    return normalize(side % 2 == 0 ? d : -d);
}
void main() {
    int square = gl_VertexIndex / 6, n = int(BODY);
    vec2 f = (vec2(float(square % n), float(square / n % n)) + corner(gl_VertexIndex % 6)) / BODY * 2.0 - 1.0;
    dir = onto(f, square / (n * n));
    vec3 u = normalize(cross(dir, abs(dir.y) < 0.8 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0))), v = cross(dir, u);
    vec3 p = dir * reach(dir), a = normalize(dir + u * 0.03), b = normalize(dir + v * 0.03);
    normal = spin(normalize(cross(b * reach(b) - p, a * reach(a) - p)));
    at = spin(p);
    gl_Position = view(at);
}
#else
layout(location = 0) in vec3 at;
layout(location = 1) in vec3 normal;
layout(location = 2) in vec3 dir;
layout(location = 0) out vec4 color;

// To the nearest cell's wall, 0 on it.
float walls(vec3 p, out float id) {
    vec3 c = floor(p - 0.5);
    float a = 9.0, b = 9.0;
    for (int i = 0; i < 8; i++) {
        vec3 k = c + vec3(float(i & 1), float((i >> 1) & 1), float(i >> 2));
        float h = hash(k.xy + k.z * 17.3), d = distance(p, k + 0.5 + 0.55 * (vec3(h, fract(h * 57.0), fract(h * 113.0)) - 0.5));
        if (d < a) { b = a; a = d; id = h; } else if (d < b) b = d;
    }
    return b - a;
}

void main() {
    vec3 n = normalize(normal), eye = normalize(vec3(0.0, 0.0, 4.4) - at);
    if (dot(n, eye) < 0.0) n = -n;
    float r = length(at), id, side = 1.0 - max(0.0, dot(n, eye));
    float edge = 1.0 - smoothstep(0.02, 0.16, walls(dir * (4.0 + r * 13.0), id));
    float light = max(0.0, dot(n, normalize(vec3(-0.5, 0.75, 0.6))));
    float loud = heard(track(dir), 0.0) * middle(dir);
    float high = smoothstep(0.66, 1.05, r + 0.10 * (id - 0.5) + 0.16 * gyroid(dir * 6.0));
    vec3 c = mix(vec3(0.05, 0.62, 0.16), vec3(0.30, 0.95, 0.42), light);
    c = mix(c, tint(0.30 + 0.35 * id), high * 0.85);
    c *= 0.22 + 0.75 * light * light + 0.30 * smoothstep(0.35, 0.6, r);
    c += mix(vec3(0.45, 1.0, 0.45), vec3(1.0, 0.75, 0.30), high) * (edge * 0.26 + pow(side, 3.0) * 0.85);
    c += vec3(0.75, 1.0, 0.80) * pow(light, 5.0) * (0.55 + 1.2 * loud) * (1.0 - high);
    c *= 1.0 + 0.9 * loud + 0.55 * exp(-drums.x * 6.0) + 0.5 * drums.z;
    color = vec4(finish(c), 1.0);
}
#endif
#endif

#ifdef CELL_PART
#ifdef VERTEX
layout(location = 0) out vec2 q;
layout(location = 1) flat out vec3 hue;
void main() {
    float i = float(gl_InstanceIndex);
    float h0 = hash(vec2(i, 1.7)), h1 = hash(vec2(i, 5.3)), h2 = hash(vec2(i, 9.1)), h3 = hash(vec2(i, 14.9));
    // They leave where the body folds outward, in strings.
    float z = h0 * 2.0 - 1.0, a = h1 * TAU;
    vec3 d = vec3(sqrt(1.0 - z * z) * vec2(cos(a), sin(a)), z);
    d = normalize(d + 0.30 * sin(d.yzx * 5.0 + 1.0) + 0.16 * sin(d.zxy * 11.0));
    float far = fract(h2 + slot * 0.012);           // 0 on the body, 1 gone
    float loud = heard(track(d), far * 13.0) * middle(d);
    float out_ = pow(far, 1.6) * (0.55 + 0.9 * loud) + 0.10 * exp(-drums.x * 5.0) * far;
    d = normalize(d + 0.10 * sin(d.zxy * 19.0 + 2.0));
    vec3 p = d * (reach(d) * (0.97 + 0.05 * h3) + out_);
    p += out_ * 0.42 * sin(p.yzx * 4.2 + slot * 0.06 + vec3(0.0, 2.0, 4.0));
    p = spin(p);
    float big = mix(0.022, 0.006, smoothstep(0.0, 0.7, far)) * (0.6 + h3 * h3 * h3 * 1.7);
    big *= smoothstep(0.0, 0.03, far) * smoothstep(1.0, 0.85, far) * (1.0 + 1.1 * loud);
    q = corner(gl_VertexIndex) * 2.0 - 1.0;
    float glint = step(0.90, hash(vec2(i, sparks))) * drums.w;
    hue = tint(clamp(far * 1.15 + 0.25 * (h3 - 0.5), 0.0, 1.0)) * (0.75 + 1.5 * loud + 0.6 * drums.z)
        + vec3(0.9, 0.9, 1.0) * glint * 1.6;
    gl_Position = view(p + vec3(q * big * (1.0 + 0.8 * glint), 0.0));
}
#else
layout(location = 0) in vec2 q;
layout(location = 1) flat in vec3 hue;
layout(location = 0) out vec4 color;
void main() {
    float r = dot(q, q);
    if (r > 1.0) discard;
    float light = max(0.0, dot(vec3(q, sqrt(1.0 - r)), normalize(vec3(-0.5, 0.75, 0.6))));
    color = vec4(finish(hue * (0.16 + 0.30 * light + 1.0 * r * r * r)), 1.0);
}
#endif
#endif

#ifdef AIR_PART
#ifdef VERTEX
layout(location = 0) out vec2 p;
void main() {
    vec2 uv = vec2(float((gl_VertexIndex << 1) & 2), float(gl_VertexIndex & 2)) * 2.0 - 1.0;
    p = uv * vec2(size.x / size.y, 1.0);
    gl_Position = vec4(uv, 0.0, 1.0);
}
#else
layout(location = 0) in vec2 p;
layout(location = 0) out vec4 color;
void main() {                    // light in the water around it
    float r = length(p), mist = 0.6 + 0.4 * smoke(vec3(p * 1.4, slot * 0.03));
    float ring = (r - 0.4 - drums.x * 1.5) / 0.20;
    vec3 c = vec3(0.05, 0.42, 0.12) * exp(-r * r * 1.7) * mist * (0.55 + 1.3 * exp(-drums.x * 5.0));
    c += vec3(0.30, 0.10, 0.22) * exp(-ring * ring - drums.x * 2.6) * mist * 0.7;
    color = vec4(1.0 - exp(-c), 0.0);
}
#endif
#endif
"""

INK = FRAME + COVER + """
const vec3 DYE[8] = vec3[8](
    vec3(1.00, 0.20, 0.10), vec3(1.00, 0.52, 0.12), vec3(1.00, 0.80, 0.45), vec3(0.95, 0.12, 0.38),
    vec3(0.05, 0.60, 0.66), vec3(0.08, 0.34, 0.95), vec3(0.45, 0.16, 0.90), vec3(0.30, 0.85, 0.70));

void main() {
    vec2 p = (uv - 0.5) * vec2(size.x / size.y, 1.0) * 2.0;
    float push = exp(-drums.x * 4.0), t = slot * 0.05;
    p *= 1.0 - 0.10 * push * exp(-dot(p, p));
    // The water: each turn of it is stirred by the one before.
    vec2 q = p;
    for (int i = 0; i < 3; i++) {
        float f = 1.3 + float(i) * 1.1;
        vec3 at = vec3(q * f, t + float(i) * 4.0);
        q += vec2(gyroid(at + vec3(0.0, 1.7, 0.0)), gyroid(at.yxz + vec3(5.2, 0.0, 1.3))) * (0.44 / f);
    }
    float r = length(q), ang = atan(q.y, q.x) + r * 1.1 - slot * 0.035;
    float ago = max(0.0, r - 0.10) * 7.5;
    float body = 0.5 + 0.5 * smoke(vec3(q * 2.6, t * 1.4));
    // Creases where the dye is drawn out thin.
    float crease = 1.0 - abs(smoke(vec3(q * 3.4 + 3.0, t)));
    crease *= crease; crease *= crease; crease *= crease;

    vec3 c = vec3(0.0);
    float all = 0.0, turn = ang / TAU * 8.0;
    int first = int(mod(floor(turn), 8.0));
    float part = smoothstep(0.15, 0.85, fract(turn));
    for (int k = 0; k < 2; k++) {
        int i = (first + k) % 8;
        float a = (k == 0 ? 1.0 - part : part) * (0.10 + 1.25 * heard(i, ago));
        c += DYE[i] * a; all += a;
    }
    c *= (0.18 + 1.15 * body * body + 1.3 * crease) * exp(-r * r * 0.30);
    c += vec3(1.0, 0.90, 0.78) * crease * crease * all * 0.8;
    c *= smoothstep(0.02, 0.35, r);         // where all eight meet
    c += vec3(1.0, 0.62, 0.35) * exp(-r * r * 9.0) * (0.12 + 0.9 * push);
    c += vec3(0.75, 0.85, 1.0) * drums.z * crease * 0.7;
    float grain = hash(floor(q * 95.0) + sparks);
    c += vec3(1.0, 0.92, 0.75) * step(0.985, grain) * drums.w * body * 1.3;
    color = vec4(finish(c), 1.0);
}
#endif
"""

MANDALA = FRAME + COVER + """
vec3 shade(float x) {            // gold, rose, teal, and round again
    return 0.55 + 0.45 * cos(TAU * (x + vec3(0.02, 0.30, 0.56)));
}

void main() {
    vec2 p = (uv - 0.5) * vec2(size.x / size.y, 1.0) * 2.0;
    float r0 = length(p), push = exp(-drums.x * 5.0);
    p *= 1.0 - 0.14 * push;
    float px = 2.6 / size.y, a = slot * 0.018;
    vec3 c = vec3(0.0);
    vec2 q = p;
    float zoom = 1.0;
    for (int i = 0; i < 4; i++) {
        // Folded into one wedge of a star, turned, and the wedge folded again.
        float wedge = TAU / (i == 0 ? 12.0 : 6.0);
        float ang = atan(q.y, q.x) + a * (i % 2 == 0 ? 1.0 : -1.6), r = length(q);
        ang = abs(mod(ang + wedge * 0.5, wedge) - wedge * 0.5);
        q = r * vec2(cos(ang), sin(ang));
        // Two tracks a layer: one draws the petals, one the ring they stand in.
        float one = heard(i, r0 * 6.0), two = heard(i + 4, r0 * 6.0);
        float petal = abs(length(q - vec2(0.62, 0.0)) - 0.30 - 0.16 * one);
        float ring = abs(r - 0.92 + 0.10 * two * cos(ang * 12.0));
        float ray = abs(q.y - 0.05 - 0.14 * q.x * two);
        float thin = px * zoom;
        vec3 hue = shade(r0 * 0.35 + float(i) * 0.21 - slot * 0.012);
        c += hue * (0.10 + 1.15 * one) * (thin * 1.6 / (petal + thin) + 0.05 * exp(-petal * 9.0));
        c += shade(r0 * 0.35 + float(i) * 0.21 + 0.33) * (0.07 + 1.0 * two)
           * (thin * 1.2 / (ring + thin) + thin * 0.8 / (ray + thin));
        c += vec3(1.0, 0.95, 0.85) * drums.w * 0.035 * thin / (length(q - vec2(0.92, 0.0)) * 0.10 + 0.002)
           * step(0.5, fract(sparks * 0.5 + float(i) * 0.5));
        q = (q - vec2(0.62, 0.0)) * 2.15;
        zoom *= 2.15;
    }
    c *= exp(-r0 * r0 * 0.28) * (1.0 + 0.9 * drums.z);
    float wave = (r0 - drums.x * 2.4) / 0.12;
    c *= 1.0 + 1.6 * exp(-wave * wave - drums.x * 2.0);
    c += vec3(1.0, 0.70, 0.35) * exp(-r0 * r0 * 26.0) * (0.10 + 0.8 * push);
    color = vec4(finish(c), 1.0);
}
#endif
"""


def _params():
    return [*(g.Param(w, "mat4", default=(0.0,) * 16) for w in WALLS),
            g.Param("drums", "vec4", default=(LONG_AGO, LONG_AGO, 0.0, 0.0)),
            g.Param("slot", "float"), g.Param("sparks", "float")]


def _frame():
    return {0: g.Block({**{w: g.param(w) for w in WALLS}, "drums": g.param("drums"), "size": g.RESOLUTION,
                        "slot": g.param("slot"), "sparks": g.param("sparks")})}


def _cover(name, source):
    """A picture that is one shader over the whole screen."""
    return g.RenderGraph(
        label=f"phonolite {name}", params=_params(),
        pipelines=[g.Pipeline("all", source, vertex_defines={"VERTEX": 1})],
        passes=[g.Pass(color=[g.Color(g.SCREEN, clear=g.CLEAR)], draws=[g.Draw("all", bindings=_frame())])])


def _colony(name):
    def part(define, **kw):
        return g.Pipeline(define, COLONY, vertex_defines={"VERTEX": 1, define: 1}, fragment_defines={define: 1}, **kw)
    return g.RenderGraph(
        label=f"phonolite {name}", params=_params(), textures=[g.Target("depth", "depth32float")],
        pipelines=[part("BODY_PART", depth_stencil=gpu.DepthStencil()),
                   part("CELL_PART", depth_stencil=gpu.DepthStencil()),
                   part("AIR_PART", targets=(gpu.ColorTarget(g.SCREEN_FORMAT, gpu.BLEND_ADD),),
                        depth_stencil=gpu.DepthStencil(depth_write=False, depth_compare="always"))],
        passes=[g.Pass(color=[g.Color(g.SCREEN, clear=(0.0, 0.0, 0.0, 1.0))], depth=g.Depth("depth"), draws=[
            g.Draw("BODY_PART", count=6 * 6 * BODY * BODY, bindings=_frame()),
            g.Draw("CELL_PART", count=6, instances=CELLS, bindings=_frame()),
            g.Draw("AIR_PART", count=3, bindings=_frame())])])


# In the order the button goes through them: the graph, and its pixels a point.
SCENES = {
    "TUNNEL": (lambda: _cover("TUNNEL", TUNNEL), 1.5),      # fine threads
    "COLONY": (lambda: _colony("COLONY"), 1.5),
    "INK": (lambda: _cover("INK", INK), 1.0),
    "MANDALA": (lambda: _cover("MANDALA", MANDALA), 1.5),
}


def scene(name: str) -> Scene:
    make, density = SCENES[name]
    return Scene(graph=make(), backdrop=(0, 0, 0), pixel_density=density, frame_rate=60, label=f"phonolite {name}")
