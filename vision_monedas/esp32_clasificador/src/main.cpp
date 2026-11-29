#include <Arduino.h>
/*
  ============================================================
  CLASIFICADOR DE MONEDAS - ESP32 (solo servo)
  ------------------------------------------------------------
  El PC (07_clasificar_y_enviar.py) manda por USB-serie el recipiente
  apenas reconoce la moneda, y el servo gira la rampa en ese instante.

  Recipientes (4):  0 = 50 y 1000   1 = 100   2 = 200   3 = 500
  (Python ya manda las de 1000 al recipiente 0.)

  Cada recipiente tiene guardado su PULSO (microsegundos). Se calibra
  a mano desde el monitor serie y queda grabado en la memoria del
  ESP32 (no se borra al desconectarlo ni al volver a subir el código).

  ---------------- COMANDOS (monitor serie, Enter al final) ----------------
  Uso normal (lo manda Python):
    B3 500_vieja 0.97   mueve al recipiente 3
    3                   mueve al recipiente 3

  Calibración:
    P1500      mueve el servo a un pulso exacto (PULSO_LIMITE_MIN - MAX)
    +   /  -   sube / baja el pulso 10 us   (++ / -- = 50 us)
    S3         GUARDA el pulso actual como posición del recipiente 3 (S0 ... S3)
    L          lista los pulsos guardados
    T          prueba: recorre los 4 recipientes, 1.5 s en cada uno
    Z          barrido lento de todo el rango (para ver hasta dónde gira)
    R          borra la calibración y vuelve a los valores teóricos
    ?          estado actual
  ============================================================
*/

#include <ESP32Servo.h>
#include <Preferences.h>

// ---------------- Configuración ----------------
const int PIN_SERVO = 18;          // señal del servo (cable naranja/amarillo)

// Límites del pulso. La librería Servo no deja salir de 500-2500 us, por eso
// el pulso se genera directo con el PWM del ESP32 y se puede ampliar.
// Si en un extremo el servo zumba o vibra, está contra su tope: no lo dejes
// ahí, guarda el recipiente un poco antes.
const int PULSO_LIMITE_MIN = 300;
const int PULSO_LIMITE_MAX = 2600;
const int PULSO_TEORICO_MIN = 500;     // para los valores iniciales (sin calibrar)
const int PULSO_TEORICO_MAX = 2500;

// Recorrido teórico del servo, solo para los valores iniciales
// antes de calibrar (360 si es de 360°, 270, o 180).
const float RANGO_SERVO_GRADOS = 360.0;

const int NUM_RECIPIENTES = 4;
const char* NOMBRE[NUM_RECIPIENTES] = {"50 y 1000", "100", "200", "500"};

// ---------------- Estado ----------------
ESP32PWM pwm;                        // PWM de 50 Hz y 16 bits (periodo 20000 us)
Preferences prefs;
int pulsoRecipiente[NUM_RECIPIENTES];
int pulsoActual = 1500;
int recipienteActual = 0;
String linea = "";

// Pulso teórico inicial (antes de calibrar): 0°, 90°, 180°, 270°
int pulsoTeorico(int r) {
  float grados = r * 360.0 / NUM_RECIPIENTES;
  if (grados > RANGO_SERVO_GRADOS) grados = RANGO_SERVO_GRADOS;
  return PULSO_TEORICO_MIN + (int)(grados / RANGO_SERVO_GRADOS * (PULSO_TEORICO_MAX - PULSO_TEORICO_MIN));
}

void moverPulso(int us) {
  pulsoActual = constrain(us, PULSO_LIMITE_MIN, PULSO_LIMITE_MAX);
  pwm.write((uint32_t)((uint64_t)pulsoActual * 65535UL / 20000UL));
}

void moverARecipiente(int r) {
  if (r < 0 || r >= NUM_RECIPIENTES) {
    Serial.printf("ERR recipiente fuera de rango: %d\n", r);
    return;
  }
  recipienteActual = r;
  moverPulso(pulsoRecipiente[r]);
  Serial.printf("OK B%d moneda %s -> pulso %d us\n", r, NOMBRE[r], pulsoActual);
}

void cargarCalibracion() {
  prefs.begin("monedas", false);
  for (int r = 0; r < NUM_RECIPIENTES; r++) {
    char k[4];
    snprintf(k, sizeof(k), "p%d", r);
    pulsoRecipiente[r] = prefs.getInt(k, pulsoTeorico(r));
  }
}

void guardarRecipiente(int r) {
  if (r < 0 || r >= NUM_RECIPIENTES) {
    Serial.println("ERR usa S0 ... S3");
    return;
  }
  char k[4];
  snprintf(k, sizeof(k), "p%d", r);
  pulsoRecipiente[r] = pulsoActual;
  prefs.putInt(k, pulsoActual);
  Serial.printf("GUARDADO recipiente %d (%s) = %d us\n", r, NOMBRE[r], pulsoActual);
}

void listar() {
  Serial.println("Calibración actual:");
  for (int r = 0; r < NUM_RECIPIENTES; r++)
    Serial.printf("  recipiente %d (%s): %d us\n", r, NOMBRE[r], pulsoRecipiente[r]);
}

void procesarLinea(String s) {
  s.trim();
  if (s.length() == 0) return;
  char c = toupper(s.charAt(0));

  if (c == 'B') {                                   // B3 500_vieja 0.97
    int esp = s.indexOf(' ');
    if (esp > 0) Serial.printf("Moneda reconocida: %s\n", s.substring(esp + 1).c_str());
    moverARecipiente(s.substring(1).toInt());
  }
  else if (c >= '0' && c <= '9') moverARecipiente(s.toInt());
  else if (c == 'P') { moverPulso(s.substring(1).toInt()); Serial.printf("pulso %d us\n", pulsoActual); }
  else if (c == '+' || c == '-') {
    int paso = (s.length() >= 2 && s.charAt(1) == c) ? 50 : 10;
    moverPulso(pulsoActual + (c == '+' ? paso : -paso));
    Serial.printf("pulso %d us\n", pulsoActual);
  }
  else if (c == 'S') guardarRecipiente(s.substring(1).toInt());
  else if (c == 'L') listar();
  else if (c == 'T') {
    for (int r = 0; r < NUM_RECIPIENTES; r++) { moverARecipiente(r); delay(1500); }
    moverARecipiente(0);
  }
  else if (c == 'Z') {
    Serial.println("Barrido: anota en qué pulso deja de moverse en cada extremo.");
    for (int us = PULSO_LIMITE_MIN; us <= PULSO_LIMITE_MAX; us += 50) {
      moverPulso(us);
      Serial.printf("pulso %d us\n", us);
      delay(400);
    }
    moverARecipiente(recipienteActual);
  }
  else if (c == 'R') {
    prefs.clear();
    for (int r = 0; r < NUM_RECIPIENTES; r++) pulsoRecipiente[r] = pulsoTeorico(r);
    Serial.println("Calibración borrada (valores teóricos).");
    listar();
  }
  else if (c == '?') Serial.printf("ESTADO recipiente %d, pulso %d us\n", recipienteActual, pulsoActual);
  else Serial.printf("ERR comando desconocido: %s\n", s.c_str());
}

void setup() {
  Serial.begin(115200);
  cargarCalibracion();

  ESP32PWM::allocateTimer(0);
  pwm.attachPin(PIN_SERVO, 50, 16);   // 50 Hz, 16 bits
  moverARecipiente(0);

  Serial.println("LISTO clasificador de monedas");
  listar();
}

void loop() {
  // Se procesa apenas llega Enter: el servo se mueve en ese mismo instante.
  while (Serial.available()) {
    char ch = (char)Serial.read();
    if (ch == '\n' || ch == '\r') { procesarLinea(linea); linea = ""; }
    else if (linea.length() < 64) linea += ch;
  }
}

/*
  CONEXIONES
   Servo rojo    -> 5 V de una fuente externa (no del pin 3V3 del ESP32)
   Servo marrón  -> GND, unido al GND del ESP32
   Servo naranja -> GPIO 18
*/