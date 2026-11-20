import heapq
import math
import random


def erlang_c_wait_minutes(arrivals_per_hour: float, service_per_hour: float, servers: int) -> float:
    if arrivals_per_hour <= 0:
        return 0.0
    if service_per_hour <= 0 or servers <= 0 or arrivals_per_hour >= servers * service_per_hour:
        return math.inf
    offered_load = arrivals_per_hour / service_per_hour
    partial = sum(offered_load**n / math.factorial(n) for n in range(servers))
    last = offered_load**servers / (math.factorial(servers) * (1 - offered_load / servers))
    probability_wait = last / (partial + last)
    return 60 * probability_wait / (servers * service_per_hour - arrivals_per_hour)


def simulate_wait_minutes(arrivals_per_hour: float, service_per_hour: float, servers: int, seed: int) -> float:
    if arrivals_per_hour <= 0:
        return 0.0
    if service_per_hour <= 0 or servers <= 0:
        return math.inf
    generator = random.Random(seed)
    available_at = [0.0] * servers
    heapq.heapify(available_at)
    arrival_at = 0.0
    waits = []
    for _ in range(800):
        arrival_at += generator.expovariate(arrivals_per_hour)
        next_available = heapq.heappop(available_at)
        start_at = max(arrival_at, next_available)
        waits.append((start_at - arrival_at) * 60)
        heapq.heappush(
            available_at,
            start_at + generator.expovariate(service_per_hour),
        )
    return sum(waits[100:]) / len(waits[100:])


def recommend_servers(
    arrivals_per_hour: float,
    service_per_hour: float,
    hour: int,
    target_wait: float,
    max_utilization: float,
    max_servers: int,
) -> dict:
    for servers in range(1, max_servers + 1):
        utilization = arrivals_per_hour / (servers * service_per_hour)
        analytical = erlang_c_wait_minutes(arrivals_per_hour, service_per_hour, servers)
        if utilization <= max_utilization and analytical <= target_wait:
            simulated = simulate_wait_minutes(arrivals_per_hour, service_per_hour, servers, seed=hour + 41027)
            return {
                "hour": hour,
                "arrivalRate": round(arrivals_per_hour, 2),
                "recommendedStaff": servers,
                "utilization": round(utilization, 3),
                "analyticalWaitMinutes": round(analytical, 2),
                "simulatedWaitMinutes": round(simulated, 2),
            }
    return {
        "hour": hour,
        "arrivalRate": round(arrivals_per_hour, 2),
        "recommendedStaff": None,
        "utilization": None,
        "analyticalWaitMinutes": None,
        "simulatedWaitMinutes": None,
    }
