// Lock for short critical sections shared by game threads and our worker.
//
// It must give the CPU away while it waits. Switch threads are scheduled by
// strict priority, so a high-priority thread spinning on a lock whose holder
// was preempted on the same core never lets that holder run again.
//
// Not recursive. Never call game code while holding one: our own hooks on it
// may want the same lock.

#pragma once

#include <atomic>

#ifndef SMOAP_HOST_TEST
#  include <hk/svc/api.h>
#endif

namespace smoap::util {

class SpinLock {
public:
    void lock() {
        for (int spins = 0; flag_.test_and_set(std::memory_order_acquire);) {
            if (++spins < 64) continue;
#ifndef SMOAP_HOST_TEST
            hk::svc::SleepThread(50'000);  // 50 us
#endif
        }
    }
    void unlock() { flag_.clear(std::memory_order_release); }

private:
    std::atomic_flag flag_ = ATOMIC_FLAG_INIT;
};

class SpinGuard {
public:
    explicit SpinGuard(SpinLock& lock) : lock_(lock) { lock_.lock(); }
    ~SpinGuard() { lock_.unlock(); }
    SpinGuard(const SpinGuard&) = delete;
    SpinGuard& operator=(const SpinGuard&) = delete;

private:
    SpinLock& lock_;
};

}  // namespace smoap::util
