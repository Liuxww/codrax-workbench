#pragma once
#include <cstddef>
#include <cstdint>
#ifdef _WIN32
#define PERFSAGE_KERNEL extern "C" __declspec(dllexport)
#else
#define PERFSAGE_KERNEL extern "C" __attribute__((visibility("default")))
#endif
// Calls borrow contiguous int64/float64 or byte buffers synchronously. Kernels never
// retain Python pointers. Decision modules use explicit policy inputs; they do
// not query Trace or own business scheduling. 0=success, 2=invalid, 4=memory.
// Index constructors own numeric copies only; their matching free functions
// release handles. Immutable handles may be queried by concurrent readers.
