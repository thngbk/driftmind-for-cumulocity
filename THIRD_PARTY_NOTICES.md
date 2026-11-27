# Third-party notices

The DriftMind packages contain open-source components. Their licence texts
travel with the packages: the application package carries one `*.LICENSE.txt`
file per bundle with the notices of the libraries in that bundle; the
microservice image carries the notices of its libraries in their jar files.
The main components are:

| Component | Used in | Licence |
|---|---|---|
| Cumulocity Web SDK (`@c8y/ngx-components`, `@c8y/client`, `@c8y/bootstrap`, `@c8y/style`) | application | Apache License 2.0 |
| Angular | application | MIT |
| ngx-bootstrap | application | MIT |
| RxJS | application | Apache License 2.0 |
| Apache ECharts (`echarts`) with ZRender | application, the 3D view | Apache License 2.0 (ECharts), BSD 3-Clause (ZRender) |
| ECharts GL (`echarts-gl`) with ClayGL | application, the 3D view | BSD 3-Clause (ECharts GL), BSD 2-Clause (ClayGL) |
| Cumulocity Microservice SDK for Java (`com.nsn.cumulocity.clients-java`) | microservice | MIT |
| Spring Boot and Spring Framework, Spring Security | microservice | Apache License 2.0 |
| Jackson | microservice | Apache License 2.0 |
| Apache Tomcat (embedded) | microservice | Apache License 2.0 |
| Logback | microservice | EPL 1.0 / LGPL 2.1 |
| Guava | microservice | Apache License 2.0 |
| Alpine Linux base image with its OpenJDK 17 package | microservice | OpenJDK: GPL v2 with Classpath Exception; Alpine packages under their own licences |

Each component remains under its own licence; the DriftMind licence applies
only to Thingbook's own code in the packages.

## Simulated plant data

`demo/data/plant-telemetry.csv` and `demo/data/plant-episodes.json` are
derived from the Skoltech Anomaly Benchmark (SKAB), https://github.com/waico/SKAB,
by Iurii D. Katser and Vyacheslav O. Kozitsin, published under the GNU
General Public License v3. The two files are distributed under that same
licence; its text is in `demo/data/COPYING` and the provenance of the files is
described in `demo/data/README.md`. The licence covers the data files only.
