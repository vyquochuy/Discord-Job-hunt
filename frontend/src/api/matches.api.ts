import { client } from './client';
import { JobMatch, TopRecommendation } from '../types/match';

export interface MatchScoreItem {
  job_id: string;
  score: number;
}

export interface MatchScoreList {
  items: MatchScoreItem[];
  total: number;
  page: number;
  page_size: number;
}

export function listMatches(page = 1, pageSize = 100): Promise<MatchScoreList> {
  return client.get(`/matches?page=${page}&page_size=${pageSize}`);
}

export function getTopRecommendations(limit = 10): Promise<TopRecommendation[]> {
  return client.get(`/matches/recommendations/top?limit=${limit}`);
}

export function getMatchDetail(jobId: string): Promise<JobMatch> {
  return client.get(`/matches/${jobId}`);
}

export function calculateMatch(jobId: string, forceRecalculate = false): Promise<JobMatch> {
  return client.post(`/matches/calculate/${jobId}`, {
    force_recalculate: forceRecalculate,
  });
}
