/*
 * Thin entry point for `sampleLinuxCppTest`.
 *
 * The CLI + self-test implementation is shared by every C++ sample
 * (`../_shared/cpp/sample.cpp`); this file only wires `main` to it.
 */

int sample_main(int argc, char **argv);

int main(int argc, char **argv) { return sample_main(argc, argv); }
