# Phedron Order Manager — Manual de usuario

Bienvenido a **Phedron Order Manager**. Esta guía rápida explica cómo iniciar sesión, personalizar su espacio de trabajo, configurar y lanzar simulaciones de pedidos y consultar resultados en vivo o históricos.

---

## 1. Inicio de sesión y menú de usuario

Inicie sesión con su cuenta corporativa cuando se le solicite. El acceso requiere un perfil de permisos de operador; si ve un aviso de acceso restringido, contacte con el administrador del sistema.

Abra el **Menú de usuario** en la barra superior en cualquier momento para ajustar sus preferencias personales:

- **Idioma:** Cambie entre inglés (`en-US`), español (`es-ES`), alemán de Austria (`de-AT`), japonés (`ja-JP`) y hebreo (`he-IL`, con diseño completo de derecha a izquierda). Los números, precios y fechas se adaptan automáticamente al idioma elegido.
- **Tema:** Elija entre **Claro**, **Oscuro** o **Sistema** para seguir la apariencia de su sistema operativo.
- **Tamaño de texto:** Ajuste la escala del texto entre **85%** y **130%**, o restablézcala al **100%**.
- **Cerrar sesión e inactividad:** Pulse **Cerrar sesión** para finalizar la sesión de forma segura. Las sesiones inactivas se cierran automáticamente tras el tiempo de espera configurado para proteger su cuenta.

---

## 2. Navegación por el espacio de trabajo

Use la barra de navegación superior (o las tarjetas de **Centro de aplicaciones**) para cambiar de vista:

- **Centro de aplicaciones:** Vista inicial con los módulos disponibles y el resumen de Perfiles de región, Perfiles de negocio, Artículos de catálogo y Simulaciones registradas. Pulse **Abrir Gestor de Pedidos** para iniciar una simulación.
- **Gestor de Pedidos:** Configure los parámetros de la simulación, inicie compradores virtuales y supervise el progreso en directo.
- **Catálogo y Clientes:** Explore productos activos, clientes regionales guardados o generados y detalles de perfiles.
- **Historial:** Consulte simulaciones pasadas o activas y vuelva a abrir el registro de transacciones de cualquier ejecución.
- **Manual:** Abra este Manual de usuario directamente dentro de la aplicación cuando necesite ayuda rápida.

---

## 3. Ejecutar una simulación en el Gestor de Pedidos

Antes de pulsar **Iniciar simulación**, configure la ejecución en el panel izquierdo:

| Parámetro | Descripción |
| :--- | :--- |
| **País y Perfil de región** | Filtre por país o elija una región (como Viena, Madrid, Londres o Ciudad de México). Pulse **Explorar ciudades** debajo del selector para buscar municipios y códigos postales cubiertos. |
| **División ISIC y Perfil de negocio** | Filtre por comercio minorista o mayorista y elija un perfil de negocio (Alimentación, Moda, Farmacia o Cash'n'Carry) para definir categorías elegibles, tamaño de cesta y mezcla de temperaturas. |
| **Número de pedidos** | Cantidad total de pedidos de clientes a simular (dentro del límite configurado para la región seleccionada, si existe). |
| **Compradores concurrentes** | Ajuste el deslizador para definir cuántos compradores virtuales operan en paralelo (dentro de los límites mínimo y máximo de la región). |
| **Tasa de clientes existentes** | Porcentaje de pedidos realizados por clientes regionales existentes en lugar de clientes nuevos (`0%` = todos nuevos, `100%` = reutilizar clientes existentes siempre que haya disponibles). Si hay menos clientes coincidentes en la base de datos (incluido `0` en una base inicial), la simulación utiliza todos los disponibles una vez y genera automáticamente el resto sin interrupciones. |
| **Modo de entrega** | **Rápido** ejecuta sin pausas, **Normal** simula tiempos humanos habituales (`2–12s`) y **Lento** espacia las llamadas (`12–30s`) para pruebas sostenidas. |

Despliegue **Opciones avanzadas** bajo el Perfil de negocio para aplicar ajustes temporales de un solo uso: active o desactive **Categorías de artículos** o zonas de **Distribución térmica** con el icono del ojo, ajuste la **Media de líneas por pedido** (`>= 1`) o el **Exceso atípico (%)** y modifique los pesos térmicos activos (la suma activa no debe superar el `100%`). Los cambios no se guardan y vuelven automáticamente a los valores predeterminados tras iniciar los pedidos.

Pulse **Iniciar simulación** para lanzar la ejecución, o pulse **Detener** en cualquier momento para cancelar limpiamente los compradores restantes.

---

## 4. Supervisión en directo y actividad de compradores

Mientras una simulación está en curso, el panel derecho se actualiza automáticamente cada pocos segundos:

- **Barra de progreso:** Muestra el avance (`Confirmados + Abortados + Fallidos`) respecto al **Número de pedidos**.
- **Contadores de resultado:** Presenta en tiempo real los totales de **Pedidos confirmados**, **Abortados** y **Fallidos**.
- **Clientes y franjas horarias:** Muestra **Clientes nuevos** frente a **Clientes reutilizados**, además de **Ajustes de franja** cuando un comprador renegocia un hueco de entrega ocupado.
- **Registro de transacciones:** Muestra cronológicamente los hitos de cada comprador:
  - Reserva de una franja de entrega (`RESERVATION_ACQUIRED`)
  - Cambio a una franja alternativa (`TIMESLOT_SWITCHED`) o anulación del último artículo (`TIMESLOT_UNDO_LINE`) si la franja se llena
  - Cancelación de la reserva (`RESERVATION_ABORT`) o reintento tras un error temporal
  - Confirmación final del pedido (`ORDER_CONFIRMED`)

---

## 5. Consultar Catálogo, Clientes e Historial

- **Pestaña Artículos:** Busque productos por nombre, código o categoría y filtre por **Zona de temperatura** (`Ambiente`, `Refrigerado`, `Congelado`, `Temperatura controlada`, `Ultracongelado`).
- **Pestaña Clientes:** Consulte clientes almacenados, tipo/clasificación, datos de contacto y direcciones regionales de entrega.
- **Pestaña Perfiles:** Filtre y compare todos los Perfiles de región (ciudades, códigos postales, concurrencia) y Perfiles de negocio (clasificación comercial, líneas medias, límite atípico y reparto térmico).
- **Historial:** Pulse **Ver registro** en cualquier fila para recargar sus contadores y el registro completo de transacciones en el **Gestor de Pedidos**.
- **Consejo de búsqueda inteligente:** Los buscadores del Catálogo, Perfiles y este Manual toleran tildes y variantes de caracteres: por ejemplo, escribir `i`, `u` o `ss` encuentra `Í`, `ï`, `ü` o `ß`.
