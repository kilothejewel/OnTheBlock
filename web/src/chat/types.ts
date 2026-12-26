// The chat API's shapes, from the generated OpenAPI types (npm run gen:api).
import type { components } from '../lib/api-types';

type Schemas = components['schemas'];

export type ChatDetail = Schemas['ChatDetail'];
export type MessageIn = Schemas['MessageIn'];
export type Stop = Schemas['StopOut'];
export type Leg = Schemas['LegOut'];
export type Feedback = Schemas['FeedbackOut'];
export type Chip = Schemas['ChipOut'];
export type StoredPlan = Schemas['PlanVersionData'];

export type StatusEvent = Schemas['StatusEvent'];
export type BriefEvent = Schemas['BriefEvent'];
export type MessageEvent = Schemas['MessageEvent'];
export type StopEvent = Schemas['StopEvent'];
export type PlanDoneEvent = Schemas['PlanDoneEvent'];
export type PlanChangeEvent = Schemas['PlanChangeEvent'];
export type AnswerEvent = Schemas['AnswerEvent'];
export type ErrorEvent = Schemas['ErrorEvent'];

export type ChatEvent = Schemas['ChatEventStream']['event'];
